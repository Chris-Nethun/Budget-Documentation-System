import io
import sys
import pandas as pd
import json
from datetime import datetime
import os
import uuid
import tempfile
import threading
from decimal import Decimal, InvalidOperation

try:
    import msoffcrypto
    from msoffcrypto.format.ooxml import OOXMLFile
except ImportError:
    msoffcrypto = None
    OOXMLFile = None

try:
    import pythoncom
except ImportError:
    pythoncom = None

try:
    import docx2pdf
except ImportError:
    docx2pdf = None

from docx import Document
import re

import budget_loader

DB_PATH = os.path.join(budget_loader.BASE_DIR, "database.xlsx")
DB_PASSWORD = os.environ.get("BUDGET_DB_PASSWORD", "123")
db_lock = threading.Lock()


def _open_workbook_bytes(path):
    """Read an Excel workbook (password-protected or plain) into a BytesIO buffer."""
    with open(path, "rb") as stream:
        raw = stream.read()

    buf = io.BytesIO(raw)
    if msoffcrypto is not None:
        try:
            office = msoffcrypto.OfficeFile(buf)
            if office.is_encrypted():
                decrypted = io.BytesIO()
                office.load_key(password=DB_PASSWORD)
                office.decrypt(decrypted)
                decrypted.seek(0)
                return decrypted
        except Exception as error:
            if raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
                raise ValueError(f"Could not decrypt database workbook: {error}") from error
    buf.seek(0)
    return buf


def read_excel_sheet(path, sheet_name):
    stream = _open_workbook_bytes(path)
    return pd.read_excel(stream, sheet_name=sheet_name, engine="openpyxl")


def read_all_sheets(path):
    stream = _open_workbook_bytes(path)
    with pd.ExcelFile(stream, engine="openpyxl") as workbook:
        return {sheet: workbook.parse(sheet) for sheet in workbook.sheet_names}


def write_all_sheets(path, sheets, password=None):
    """Atomically write all sheets to path, encrypted with DB_PASSWORD by default."""
    database_path = os.path.abspath(path)
    pwd = DB_PASSWORD if password is None else password

    plain_buf = io.BytesIO()
    with pd.ExcelWriter(plain_buf, engine="openpyxl") as writer:
        for sheet, frame in sheets.items():
            frame.to_excel(writer, sheet_name=sheet, index=False)
    plain_buf.seek(0)

    descriptor, temporary_path = tempfile.mkstemp(
        prefix=".budget-ledger-", suffix=".xlsx", dir=os.path.dirname(database_path)
    )
    try:
        with os.fdopen(descriptor, "wb") as out_file:
            if pwd:
                if OOXMLFile is None:
                    raise RuntimeError("msoffcrypto-tool is required to write password-protected database.xlsx")
                OOXMLFile(plain_buf).encrypt(pwd, out_file)
            else:
                out_file.write(plain_buf.getvalue())
            out_file.flush()
            os.fsync(out_file.fileno())
        os.replace(temporary_path, database_path)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _resolve_template_path(filename):
    """Locate a Word template in the active data dir first, then bundled app directories."""
    candidates = [
        os.path.dirname(os.path.abspath(DB_PATH)),
        os.path.dirname(os.path.abspath(__file__)),
    ]
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.extend([
            exe_dir,
            os.path.dirname(exe_dir),
            os.path.join(os.path.dirname(exe_dir), "budget-data"),
            getattr(sys, "_MEIPASS", exe_dir),
        ])
    for folder in candidates:
        path = os.path.join(folder, filename)
        if os.path.isfile(path):
            return path
    return filename


def _canonical_code(raw_value):
    text = str(raw_value).strip()
    try:
        return budget_loader.normalize_code(text)
    except ValueError:
        return text


def get_employee(emp_id):
    try:
        df = read_excel_sheet(DB_PATH, sheet_name='Employees')
        emp = df[df['Employee ID'].astype(str).str.strip() == str(emp_id).strip()]
        if emp.empty:
            return {"status": "error", "message": "Employee ID not found"}
        data = emp.iloc[0].to_dict()
        data = {k: (str(v) if pd.isna(v) else v) for k, v in data.items()}
        return {"status": "success", "data": data}
    except Exception as e:
        return {"status": "error", "message": str(e)}


def get_budgets():
    try:
        error = budget_loader.ensure_current()
        if error:
            return error
        return {"status": "success", "data": _catalog_with_balances()}
    except Exception as e:
        return {"status": "error", "message": str(e)}


def save_budgets(payload):
    with db_lock:
        result = budget_loader.save_new_budget(payload)
        if result.get("status") != "success":
            return result
        try:
            result["data"] = _catalog_with_balances()
        except Exception:
            result["data"] = budget_loader.read_catalog()
        return result


def _number(value):
    return int(value) if value == value.to_integral_value() else float(value)


def _catalog_with_balances(catalog=None):
    catalog = catalog or budget_loader.read_catalog()
    vouchers = read_excel_sheet(DB_PATH, sheet_name="Vouchers")
    if "Sub Budget Code" not in vouchers or "Amount" not in vouchers:
        raise ValueError("Vouchers sheet is missing required budget columns")

    spent_by_code = {}
    for _, row in vouchers.iterrows():
        raw_code = row["Sub Budget Code"]
        value = row["Amount"]
        if pd.isna(raw_code) or pd.isna(value):
            continue
        try:
            code = _canonical_code(raw_code)
            amount = Decimal(str(value))
        except (ValueError, InvalidOperation) as error:
            raise ValueError(f"Invalid voucher budget entry: {raw_code}, {value}") from error
        if not amount.is_finite():
            raise ValueError(f"Invalid voucher amount for {code}: {value}")
        key = code.casefold()
        spent_by_code[key] = spent_by_code.get(key, Decimal("0")) + amount

    for main in catalog["main"]:
        key = f"{main['code']}. {main['name']}"
        for line in catalog["sub"].get(key, []):
            allocated = Decimal(str(line["allocated"]))
            line_code_key = _canonical_code(line["code"]).casefold()
            spent = spent_by_code.get(line_code_key, Decimal("0"))
            line["spent"] = _number(spent)
            line["remaining"] = _number(allocated - spent)
    return catalog


def _find_main_entry(catalog, budget_code):
    target = str(budget_code).strip().casefold()
    for item in catalog["main"]:
        if item["code"].strip().casefold() == target:
            return item
    return None


def _find_sub_entry(catalog, budget_code):
    raw_target = str(budget_code).strip().casefold()
    canon_target = _canonical_code(budget_code).casefold()
    for main in catalog["main"]:
        key = f"{main['code']}. {main['name']}"
        for line in catalog["sub"].get(key, []):
            line_raw = line["code"].strip().casefold()
            line_canon = _canonical_code(line["code"]).casefold()
            if line_raw == raw_target or line_canon == canon_target:
                return main, line
    return None, None


def _balance_data(budget_code, catalog=None):
    try:
        catalog = _catalog_with_balances(catalog)
        main = _find_main_entry(catalog, budget_code)
        if main:
            lines = catalog["sub"].get(f"{main['code']}. {main['name']}", [])
            allocated = sum((Decimal(str(line["allocated"])) for line in lines), Decimal("0"))
            spent = sum((Decimal(str(line["spent"])) for line in lines), Decimal("0"))
            remaining = allocated - spent
            return {
                "status": "success",
                "data": {
                    "budgetCode": main["code"],
                    "mainBudgetCode": main["code"],
                    "allocated": _number(allocated),
                    "spent": _number(spent),
                    "remaining": _number(remaining),
                },
            }

        _, line = _find_sub_entry(catalog, budget_code)
        if line is None:
            return {"status": "error", "message": f"Unknown budget code: {budget_code}"}
        return {
            "status": "success",
            "data": {
                "budgetCode": line["code"],
                "subBudgetCode": line["code"],
                "allocated": line["allocated"],
                "spent": line["spent"],
                "remaining": line["remaining"],
            },
        }
    except Exception as error:
        return {"status": "error", "message": str(error)}


def get_balance(budget_code):
    error = budget_loader.ensure_current()
    if error:
        return error
    return _balance_data(str(budget_code).strip())


def _write_ledger(emp_id, amount, date_str, main_budget, sub_budget, payment_method,
                  prepared_by, description, voucher_id, remaining):
    database_path = os.path.abspath(DB_PATH)
    sheets = read_all_sheets(database_path)

    vouchers_df = sheets["Vouchers"]
    new_voucher = pd.DataFrame([{
        "Voucher ID": voucher_id,
        "Employee ID": emp_id,
        "Amount": float(amount),
        "Date": date_str,
        "Status": "Approved",
        "Main Budget Code": main_budget,
        "Sub Budget Code": sub_budget,
        "Payment Method": payment_method,
        "Prepared By": prepared_by,
    }])
    sheets["Vouchers"] = (
        new_voucher.reindex(columns=vouchers_df.columns)
        if vouchers_df.empty
        else pd.concat([vouchers_df, new_voucher], ignore_index=True)
    )

    transactions_df = sheets["Transactions"]
    new_transaction = pd.DataFrame([{
        "Transaction Type": "Voucher Payment",
        "Amount": float(amount),
        "Remaining Balance": _number(remaining),
        "Date": date_str,
        "Description": f"Voucher {voucher_id} for {description}",
        "Main Budget Code": main_budget,
        "Sub Budget Code": sub_budget,
        "Payment Method": payment_method,
        "Prepared By": prepared_by,
    }])
    sheets["Transactions"] = (
        new_transaction.reindex(columns=transactions_df.columns)
        if transactions_df.empty
        else pd.concat([transactions_df, new_transaction], ignore_index=True)
    )

    write_all_sheets(database_path, sheets)


def _process_transaction(emp_id, main_budget, sub_budget, amount, description,
                         payment_method, prepared_by):
    employee_result = get_employee(emp_id)
    if employee_result.get("status") != "success":
        if employee_result.get("message") == "Employee ID not found":
            return {"status": "error", "message": "Employee ID not found"}
        return employee_result

    try:
        amount_value = Decimal(str(amount).replace(",", "").strip())
    except InvalidOperation:
        return {"status": "error", "message": "Amount must be a valid number"}
    if not amount_value.is_finite() or amount_value <= 0:
        return {"status": "error", "message": "Amount must be greater than zero"}

    raw_sub_budget = str(sub_budget).strip()
    if not raw_sub_budget:
        return {"status": "error", "message": "Sub budget code is required"}

    try:
        catalog = budget_loader.read_catalog()
    except (OSError, ValueError) as error:
        return {"status": "error", "message": str(error)}

    main_entry, sub_entry = _find_sub_entry(catalog, raw_sub_budget)
    if sub_entry is None or main_entry is None:
        return {"status": "error", "message": f"Unknown budget code: {raw_sub_budget}"}

    sub_budget = sub_entry["code"]
    main_code = main_entry["code"]
    main_value = str(main_budget).strip()
    accepted_main_values = {
        main_code.casefold(),
        main_entry["name"].casefold(),
        f"{main_code}. {main_entry['name']}".casefold(),
    }
    if main_value.casefold() not in accepted_main_values:
        return {
            "status": "error",
            "message": f"Sub budget {sub_budget} does not belong to main budget {main_value}.",
        }

    balance_result = _balance_data(sub_budget, catalog)
    if balance_result.get("status") != "success":
        return balance_result
    balance = balance_result["data"]
    available = Decimal(str(balance["remaining"]))
    if amount_value > available:
        return {
            "status": "error",
            "message": (
                f"Amount exceeds the remaining balance for {sub_budget} "
                f"({balance['remaining']})."
            ),
        }

    emp_data = employee_result["data"]

    def employee_value(key):
        value = emp_data.get(key)
        if pd.isna(value) or str(value).strip().lower() == "nan":
            return ""
        return str(value)

    emp_name = employee_value("Name")
    bank_name = employee_value("Bank Name")
    ac_number = employee_value("AC number")
    bank_details = f"{bank_name} - {ac_number}".strip(" -")

    voucher_id = f"V-{uuid.uuid4().hex[:6].upper()}"
    date_str = datetime.now().strftime("%Y-%m-%d")
    output_dir = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "Output")
    os.makedirs(output_dir, exist_ok=True)
    files = [
        os.path.join(output_dir, f"{date_str}_voucher_{voucher_id}.docx"),
        os.path.join(output_dir, f"{date_str}_voucher_{voucher_id}.pdf"),
        os.path.join(output_dir, f"{date_str}_cover_{voucher_id}.docx"),
        os.path.join(output_dir, f"{date_str}_cover_{voucher_id}.pdf"),
    ]

    try:
        if pythoncom is not None:
            pythoncom.CoInitialize()
        if docx2pdf is None:
            raise RuntimeError("docx2pdf is required for PDF generation")

        doc_v = Document(_resolve_template_path("VoucherTemplate.docx"))
        for paragraph in doc_v.paragraphs:
            if "Name:" in paragraph.text:
                paragraph.text = paragraph.text.replace("Name:", f"Name: {emp_name}")
            if "Payable To:" in paragraph.text:
                paragraph.text = paragraph.text.replace(
                    "Payable To:", f"Payable To: {emp_name} ({emp_id})"
                )
            if paragraph.text.strip() == "Prepared by":
                paragraph.text = f"Prepared by: {prepared_by}"
            elif "Prepared by" in paragraph.text and len(paragraph.text) < 20:
                paragraph.text = paragraph.text.replace("Prepared by", f"Prepared by: {prepared_by}")

        if doc_v.tables and len(doc_v.tables[0].rows) > 1:
            table = doc_v.tables[0]
            table.rows[1].cells[0].text = date_str
            table.rows[1].cells[1].text = description
            table.rows[1].cells[2].text = str(amount_value)
            table.rows[1].cells[3].text = str(amount_value)
            if len(table.rows) > 2:
                table.rows[2].cells[3].text = str(amount_value)
        doc_v.save(files[0])
        docx2pdf.convert(files[0], files[1])

        doc_c = Document(_resolve_template_path("CoverLetterTemplate.docx"))
        for paragraph in doc_c.paragraphs:
            if paragraph.text.strip() == "Date":
                paragraph.text = date_str
            if "Budget Name" in paragraph.text:
                paragraph.text = (
                    paragraph.text.replace("Budget Name", main_budget)
                    .replace("Year", str(datetime.now().year))
                    .replace("Budget Code", sub_budget)
                )
            if "Prepared by" in paragraph.text and ".........." in paragraph.text:
                paragraph.text = re.sub(
                    r"Prepared by \.+", f"Prepared by: {prepared_by}".ljust(45), paragraph.text
                )

        if doc_c.tables and len(doc_c.tables[0].rows) > 1:
            table = doc_c.tables[0]
            table.rows[1].cells[0].text = "1"
            table.rows[1].cells[1].text = emp_name
            table.rows[1].cells[2].text = description
            table.rows[1].cells[3].text = payment_method
            table.rows[1].cells[4].text = bank_details
            table.rows[1].cells[8].text = str(amount_value)
        doc_c.save(files[2])
        docx2pdf.convert(files[2], files[3])
    except Exception as error:
        for file_path in files:
            if os.path.exists(file_path):
                os.remove(file_path)
        return {"status": "error", "message": f"Document generation failed: {error}"}

    remaining = available - amount_value
    try:
        _write_ledger(
            emp_id, amount_value, date_str, main_budget, sub_budget, payment_method,
            prepared_by, description, voucher_id, remaining,
        )
    except Exception as error:
        for file_path in files:
            if os.path.exists(file_path):
                os.remove(file_path)
        return {"status": "error", "message": f"Transaction was not recorded: {error}"}

    return {
        "status": "success",
        "message": f"Transaction approved. Voucher {voucher_id} generated.",
        "voucher_id": voucher_id,
        "remaining_balance": _number(remaining),
    }


def process_transaction(emp_id, main_budget, sub_budget, amount, description,
                        payment_method, prepared_by):
    with db_lock:
        error = budget_loader.ensure_current()
        if error:
            return error
        return _process_transaction(
            emp_id, main_budget, sub_budget, amount, description, payment_method, prepared_by
        )


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(json.dumps({"status": "error", "message": "No command provided"}))
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == 'get_employee':
        print(json.dumps(get_employee(sys.argv[2])))
    elif cmd == 'get_budgets':
        print(json.dumps(get_budgets()))
    elif cmd == 'save_budgets':
        print(json.dumps(save_budgets(json.loads(sys.stdin.read() or "{}"))))
    elif cmd == 'process':
        emp_id = sys.argv[2]
        main_budget = sys.argv[3]
        sub_budget = sys.argv[4]
        amount = sys.argv[5]
        desc = sys.argv[6]
        payment = sys.argv[7]
        prepared_by = sys.argv[8]
        print(json.dumps(process_transaction(emp_id, main_budget, sub_budget, amount, desc, payment, prepared_by)))
