"""Parse budget.csv and manage atomic updates to budgets_extracted.json."""
import csv
import json
import math
import os
import re
import shutil
import sys
import tempfile
import threading
from datetime import datetime
from decimal import Decimal, InvalidOperation


APP_DATA_FOLDER_NAME = "BudgetDocSystem"


def get_default_data_dir():
    """Return user-writable data dir (%LOCALAPPDATA%\\BudgetDocSystem when packaged/configured)."""
    override = os.environ.get("BUDGET_APP_DATA_DIR", "").strip()
    if override:
        return os.path.abspath(override)
    if getattr(sys, "frozen", False):
        local_app_data = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(local_app_data, APP_DATA_FOLDER_NAME)
    return os.path.dirname(os.path.abspath(__file__))


BASE_DIR = get_default_data_dir()
BUDGET_CSV = os.path.join(BASE_DIR, "budget.csv")
BUDGETS_JSON = os.path.join(BASE_DIR, "budgets_extracted.json")
MAIN_CODES = ("B", "C", "D", "E")
LOADER_VERSION = "2"

_lock = threading.Lock()


def _number(value):
    return int(value) if value == value.to_integral_value() else float(value)


def normalize_code(value):
    code = re.sub(r"\s+", "", value.strip().upper()).replace(",", ".")
    if code == "C":
        return code
    match = re.fullmatch(r"([BCDE])\.?(\d+(?:\.\d+)*)", code)
    if not match:
        raise ValueError(f"unsupported budget code {value!r}")
    return match.group(1) + match.group(2)


def _is_total_row(name):
    normalized = " ".join(name.upper().replace("_", " ").split())
    return bool(re.match(r"^(?:(?:SUB|GRAND)\s+)?TOTAL\b", normalized))


def _parse_amount(amount_text, line_number):
    try:
        amount = Decimal(amount_text.replace(",", "").replace("Rs.", "").strip())
    except InvalidOperation as error:
        raise ValueError(f"line {line_number} has invalid amount {amount_text!r}") from error
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"line {line_number} has an invalid negative or non-finite amount")
    return amount


def parse_budget_csv(path=None):
    csv_path = path or BUDGET_CSV
    with open(csv_path, encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))

    amount_column = None
    header_index = None
    for index, row in enumerate(rows):
        for column, value in enumerate(row):
            normalized = " ".join(value.lower().split())
            if "estimated revenue" in normalized and "cost" in normalized:
                header_index = index
                amount_column = column
                break
        if header_index is not None:
            break
    if header_index is None:
        raise ValueError("the 'Estimated revenue / Cost' column was not found")

    main_rows = {}
    payable_rows = []
    seen_codes = set()
    contribution = None
    for line_number, row in enumerate(rows[header_index + 1:], start=header_index + 2):
        raw_code = row[0].strip() if row else ""
        name = row[1].strip() if len(row) > 1 else ""
        compact_code = re.sub(r"\s+", "", raw_code.upper())
        if not compact_code or re.match(r"^A(?:$|[.,\d])", compact_code):
            continue
        if _is_total_row(name):
            continue

        if compact_code in MAIN_CODES:
            if not name:
                raise ValueError(f"line {line_number} has no name for main code {compact_code}")
            if compact_code in main_rows:
                raise ValueError(f"line {line_number} repeats main budget code {compact_code}")
            main_rows[compact_code] = {"code": compact_code, "name": name}
            if compact_code != "C":
                continue
            if len(row) <= amount_column or not row[amount_column].strip():
                raise ValueError(f"line {line_number} has no allocation for main budget C")
            amount = _parse_amount(row[amount_column].strip(), line_number)
            if amount <= 0:
                raise ValueError(f"line {line_number} must give main budget C a positive allocation")
            contribution = (line_number, "C", name, amount)
            continue

        if len(row) <= amount_column:
            raise ValueError(f"line {line_number} is missing the amount column")
        amount_text = row[amount_column].strip()
        if not amount_text:
            continue
        amount = _parse_amount(amount_text, line_number)
        if amount == 0:
            continue
        if not name:
            raise ValueError(f"line {line_number} has an amount but no description")

        try:
            code = normalize_code(raw_code)
        except ValueError as error:
            raise ValueError(f"line {line_number}: {error}") from error
        if code == "C":
            raise ValueError(f"line {line_number} repeats main budget code C")
        if code[0] == "C":
            raise ValueError(f"line {line_number} gives C an unsupported child budget code {code}")
        if code in seen_codes:
            raise ValueError(f"line {line_number} repeats budget code {code}")
        seen_codes.add(code)
        payable_rows.append((line_number, code, name, amount))

    missing_main = [code for code in MAIN_CODES if code not in main_rows]
    if missing_main:
        raise ValueError("missing main budget codes: " + ", ".join(missing_main))
    if contribution is None:
        raise ValueError("main budget C must have a positive allocation")

    sub = {f"{code}. {main_rows[code]['name']}": [] for code in MAIN_CODES}
    for line_number, code, name, amount in payable_rows:
        parent = code[0]
        sub[f"{parent}. {main_rows[parent]['name']}"].append({
            "code": code,
            "name": name,
            "allocated": _number(amount),
        })

    _, code, name, amount = contribution
    sub[f"C. {main_rows['C']['name']}"].append({
        "code": code,
        "name": name,
        "allocated": _number(amount),
    })

    return {
        "main": [main_rows[code] for code in MAIN_CODES],
        "sub": sub,
    }


def _parse_allocated_value(raw_value, label):
    """Validate allocated value and convert to int or float (never str/bool)."""
    if isinstance(raw_value, bool) or raw_value is None:
        raise ValueError(f"Allocated value for '{label}' must be a valid number.")

    if isinstance(raw_value, int):
        if raw_value < 0:
            raise ValueError(f"Allocated value for '{label}' cannot be negative.")
        return raw_value

    if isinstance(raw_value, float):
        if not math.isfinite(raw_value) or raw_value < 0:
            raise ValueError(f"Allocated value for '{label}' must be a valid non-negative number.")
        return int(raw_value) if raw_value.is_integer() else raw_value

    if isinstance(raw_value, str):
        cleaned = raw_value.replace(",", "").strip()
        if not cleaned:
            raise ValueError(f"Allocated value for '{label}' is required.")
        try:
            amount = Decimal(cleaned)
        except InvalidOperation as error:
            raise ValueError(f"Allocated value for '{label}' must be a valid number.") from error
        if not amount.is_finite() or amount < 0:
            raise ValueError(f"Allocated value for '{label}' must be a valid non-negative number.")
        return _number(amount)

    raise ValueError(f"Allocated value for '{label}' must be a valid number.")


def validate_and_normalize_budget_payload(payload):
    """Validate and normalize a New Budget payload to the exact budgets_extracted.json schema."""
    if not isinstance(payload, dict):
        raise ValueError("Budget data must be a JSON object.")

    raw_main = payload.get("main")
    raw_sub = payload.get("sub")
    if not isinstance(raw_main, list) or len(raw_main) == 0:
        raise ValueError("At least one Main Budget category is required.")
    if not isinstance(raw_sub, dict):
        raise ValueError("Budget data must contain a 'sub' mapping.")

    normalized_main = []
    normalized_sub = {}
    seen_main_codes = set()
    seen_sub_codes = set()

    for idx, item in enumerate(raw_main, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Main Budget #{idx} is invalid.")
        code = str(item.get("code", "")).strip()
        name = str(item.get("name", "")).strip()
        if not code:
            raise ValueError(f"Main Budget #{idx} is missing a Main Budget Code.")
        if not name:
            raise ValueError(f"Main Budget '{code}' is missing a Main Budget Name.")

        main_key_cf = code.casefold()
        if main_key_cf in seen_main_codes:
            raise ValueError(f"Duplicate Main Budget Code: '{code}'.")
        seen_main_codes.add(main_key_cf)

        normalized_main.append({"code": code, "name": name})

        sub_key = f"{code}. {name}"
        if sub_key not in raw_sub:
            raise ValueError(f"Missing sub-budget list for '{sub_key}'.")

        sub_rows = raw_sub[sub_key]
        if not isinstance(sub_rows, list) or len(sub_rows) == 0:
            raise ValueError(f"Main Budget '{sub_key}' must have at least one budget line.")

        normalized_lines = []
        for row_idx, row in enumerate(sub_rows, start=1):
            if not isinstance(row, dict):
                raise ValueError(f"Sub-budget #{row_idx} under '{sub_key}' is invalid.")
            sub_code = str(row.get("code", "")).strip()
            sub_name = str(row.get("name", "")).strip()
            if not sub_code:
                raise ValueError(f"Sub-budget #{row_idx} under '{sub_key}' is missing a Sub Budget Code.")
            if not sub_name:
                raise ValueError(f"Sub-budget '{sub_code}' under '{sub_key}' is missing a Sub Budget Name.")

            sub_key_cf = sub_code.casefold()
            if sub_key_cf in seen_sub_codes:
                raise ValueError(f"Duplicate Sub Budget Code: '{sub_code}'.")
            seen_sub_codes.add(sub_key_cf)

            allocated = _parse_allocated_value(row.get("allocated"), sub_code)
            normalized_lines.append({
                "code": sub_code,
                "name": sub_name,
                "allocated": allocated,
            })

        normalized_sub[sub_key] = normalized_lines

    return {
        "main": normalized_main,
        "sub": normalized_sub,
    }


def _atomic_write(path, write):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(prefix=".budget-", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)


def save_new_budget(payload):
    """
    Safely replace budgets_extracted.json using the exact atomic .tmp + backup sequence:
      1. Serialize and write to budgets_extracted.tmp in the same folder.
      2. Flush, close, and read/parse budgets_extracted.tmp back in to verify valid JSON.
      3. Copy existing budgets_extracted.json (if it exists) to backups/budgets_extracted_YYYYMMDD_HHMMSS.json.
      4. Atomically replace budgets_extracted.json with budgets_extracted.tmp via os.replace().
      5. If any error occurs before step 4, delete budgets_extracted.tmp and leave budgets_extracted.json untouched.
    """
    target_path = os.path.abspath(BUDGETS_JSON)
    target_dir = os.path.dirname(target_path)
    tmp_path = os.path.join(target_dir, "budgets_extracted.tmp")
    backups_dir = os.path.join(target_dir, "backups")
    mtime_path = target_path + ".source-mtime"

    replaced = False
    backup_path = ""

    with _lock:
        try:
            budget_data = validate_and_normalize_budget_payload(payload)
            serialized = json.dumps(budget_data, indent=4, ensure_ascii=False)
            os.makedirs(target_dir, exist_ok=True)

            # Step 1 & Step 2a: Write to budgets_extracted.tmp, flush, fsync, and close
            with open(tmp_path, "w", encoding="utf-8", newline="") as tmp_stream:
                tmp_stream.write(serialized)
                tmp_stream.flush()
                os.fsync(tmp_stream.fileno())

            # Step 2b: Read and parse budgets_extracted.tmp back in to verify valid JSON
            with open(tmp_path, "r", encoding="utf-8") as verify_stream:
                verified = json.load(verify_stream)

            if (
                not isinstance(verified, dict)
                or not isinstance(verified.get("main"), list)
                or not isinstance(verified.get("sub"), dict)
                or len(verified["main"]) != len(budget_data["main"])
            ):
                raise ValueError("Verification of budgets_extracted.tmp failed.")

            # Step 3: Back up existing budgets_extracted.json before replacing
            if os.path.isfile(target_path):
                os.makedirs(backups_dir, exist_ok=True)
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                candidate = os.path.join(backups_dir, f"budgets_extracted_{timestamp}.json")
                suffix = 1
                while os.path.exists(candidate):
                    candidate = os.path.join(backups_dir, f"budgets_extracted_{timestamp}_{suffix}.json")
                    suffix += 1
                shutil.copy2(target_path, candidate)
                backup_path = candidate

            # Step 4: Atomically replace budgets_extracted.json with budgets_extracted.tmp
            os.replace(tmp_path, target_path)
            replaced = True

            # Sync source-mtime to current budget.csv so periodic refreshes preserve this custom budget
            csv_path = BUDGET_CSV
            if os.path.isfile(csv_path):
                source_signature = f"{LOADER_VERSION}:{os.stat(csv_path).st_mtime_ns}"
                _atomic_write(mtime_path, lambda stream: stream.write(source_signature))

            return {
                "status": "success",
                "message": "New budget saved successfully.",
                "budgets_path": target_path,
                "backup_path": backup_path,
            }
        except Exception as error:
            # Step 5: Delete budgets_extracted.tmp on error before step 4; leave active file untouched
            if not replaced and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            return {
                "status": "error",
                "message": f"Could not save new budget: {error}",
            }


def ensure_current():
    csv_path = BUDGET_CSV
    json_path = BUDGETS_JSON
    mtime_path = json_path + ".source-mtime"
    with _lock:
        if not os.path.isfile(csv_path) and os.path.isfile(json_path):
            return None

        try:
            source_mtime = os.stat(csv_path).st_mtime_ns
            source_signature = f"{LOADER_VERSION}:{source_mtime}"
            if os.path.isfile(json_path) and os.path.isfile(mtime_path):
                with open(mtime_path, encoding="utf-8") as stream:
                    if stream.read().strip() == source_signature:
                        return None

            catalog = parse_budget_csv(csv_path)
        except (OSError, ValueError, csv.Error) as error:
            fallback_message = (
                "The last good budget catalog was kept."
                if os.path.isfile(json_path)
                else "No existing budget catalog is available."
            )
            return {
                "status": "error",
                "message": (
                    f"Could not load {os.path.basename(csv_path)}: {error}. "
                    f"{fallback_message}"
                ),
            }

        try:
            _atomic_write(
                json_path,
                lambda stream: json.dump(catalog, stream, indent=4, ensure_ascii=False),
            )
            _atomic_write(mtime_path, lambda stream: stream.write(source_signature))
        except OSError as error:
            return {
                "status": "error",
                "message": f"Could not save the refreshed budget catalog: {error}",
            }
    return None


def read_catalog():
    with open(BUDGETS_JSON, encoding="utf-8") as stream:
        return json.load(stream)
