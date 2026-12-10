# Budget Documentation System

A Windows desktop application for preparing budget transactions, managing budget structures, maintaining voucher records, and generating approval documents.

## Download (Windows Installer)

- **[Download Budget Documentation System Setup 2.0.0.exe (Direct Download)](https://github.com/Chris-Nethun/Budget-Documentation-System/releases/latest/download/Budget.Documentation.System.Setup.2.0.0.exe)**
- Or browse all builds on the **[GitHub Releases page](https://github.com/Chris-Nethun/Budget-Documentation-System/releases)**.

> **Requirements on the target PC:** Windows 10 or 11 (64-bit) and Microsoft Word (for `.docx` → `.pdf` conversion). Python and Node.js are **not** required. If Windows SmartScreen appears on first run because the installer is unsigned, click **More info → Run anyway**.

## Architecture

The application combines a **React + Electron** desktop interface with a **Python** backend (`desktop_api.py`, `backend.py`, `budget_loader.py`). For standalone Windows distribution, the Python backend and all required libraries are bundled via **PyInstaller** into `backend\desktop_api.exe`, and the complete desktop application can be packaged into a standalone Windows installer (`Setup.exe`) using **Electron Builder (NSIS)** or **Inno Setup 6** so target Windows PCs do **not** need Python or any Python packages installed.

## Features

- **Tabbed Workspace**:
  - **Create Transaction** – Clean main view focused on Employee lookup, Payment details, live budget balance bar, and Voucher Preview.
  - **Recent Vouchers** – Dedicated tab (with a live voucher count badge) to review past vouchers and open or reveal generated PDF/Word files.
- **New Budget Manager**:
  - Click **New Budget** in the top bar to open a confirmation warning before creating a new budget.
  - Grouped form by Main Budget category (`+ Add Main Budget`, `Remove Main Budget`).
  - Supports multi-line sub-budgets (`Sub Budget Code`, `Sub Budget Name`, `Allocated Value`, `Remove Row`, `+ Add Sub-Budget Line`) as well as single-item categories via **"Single budget item (no sub-budgets)"**.
  - Trims leading/trailing whitespace, prevents duplicate Main/Sub budget codes, strips commas (`360,000` → `360000`), and validates numeric allocated values.
  - Saves safely using a 5-step atomic sequence:
    1. Serializes and writes to `budgets_extracted.tmp` in the same folder.
    2. Flushes, closes, and reads/parses `budgets_extracted.tmp` back in to verify valid JSON.
    3. Copies the existing `budgets_extracted.json` into `backups\budgets_extracted_YYYYMMDD_HHMMSS.json`.
    4. Atomically replaces `budgets_extracted.json` via `os.replace()`.
    5. Deletes `budgets_extracted.tmp` and leaves the original file untouched if any error occurs before step 4.
  - Immediately reloads the new budget into the UI after saving.
- **Password-Protected Excel Ledger (`database.xlsx`)**:
  - Transparently decrypts and atomically re-encrypts `database.xlsx` using AES encryption (`msoffcrypto-tool`, default password `123`, configurable via `BUDGET_DB_PASSWORD`).
  - Newly installed instances start clean with the initial budget (`0` spent, 100% remaining), all stored employees, and `0` previous vouchers or transactions.
- **Employee Lookup, Live Balances & Document Generation**:
  - Search employees by Employee ID or name and auto-fill stored details.
  - View live allocated, spent, and remaining balances for main and sub-budget lines and block transactions that exceed remaining funds.
  - Generate Voucher and Cover Letter `.docx` and `.pdf` documents and update the `Vouchers` and `Transactions` sheets in `database.xlsx`.

## User Data Directory (`%LOCALAPPDATA%\BudgetDocSystem\`)

All user-editable files are stored in `%LOCALAPPDATA%\BudgetDocSystem\` instead of `C:\Program Files\` so Windows write permissions never block updates:

```text
%LOCALAPPDATA%\BudgetDocSystem\
├── budgets_extracted.json                 # Active budget catalog
├── budget.csv                             # Optional CSV source
├── database.xlsx                          # Encrypted Excel database (Employees, Vouchers, Transactions)
├── VoucherTemplate.docx                   # Voucher Word template
├── CoverLetterTemplate.docx               # Cover letter Word template
├── backups\                               # Timestamped backups created before every New Budget replacement
│   └── budgets_extracted_YYYYMMDD_HHMMSS.json
└── Output\                                # Generated Voucher & Cover Letter (.docx and .pdf) files
```

On first launch, missing seed files are automatically copied from the installed application's `resources\budget-data\` folder. Click **Show database.xlsx** in the top bar to open the active data directory. You can override the data directory for isolated testing by setting the `BUDGET_APP_DATA_DIR` environment variable.

## Project Structure (`app/`)

- `frontend/` – React UI (`src/`), Electron desktop shell (`electron/`), and Electron packaging config (`package.json`)
- `frontend/src/components/NewBudgetModal.jsx` – Grouped New Budget entry form and client-side validation
- `backend.py` – Encrypted Excel read/write, document generation, live balance checks, and ledger updates
- `budget_loader.py` – CSV catalog loader and atomic `.tmp` + backup `save_new_budget()` persistence
- `desktop_api.py` – Electron IPC JSON bridge
- `backend.spec` – PyInstaller specification producing `dist\backend\desktop_api.exe`
- `BudgetApp.iss` – Inno Setup 6 script producing `installer_output\BudgetDocSystem_Setup.exe`
- `build_installer.ps1` – Automated build script (PyInstaller + Vite/Electron + Inno Setup)
- `database.xlsx` – Clean, password-protected (`123`) seed workbook (employees only; no prior transactions)
- `budgets_extracted.json`, `budget.csv` – Initial budget catalog
- `VoucherTemplate.docx`, `CoverLetterTemplate.docx` – Word document templates
- `tests/test_budget.py` – Automated pytest suite

## Requirements

### Target End-User PC (Installed via `Setup.exe`)

- Windows 10 or 11 (64-bit). **No Python installation required.**
- Microsoft Word installed for PDF conversion (`docx2pdf` uses Word automation).

### Developer / Build PC

- Windows 10 or 11 (64-bit)
- Python 3.9+ with packages:
  ```bash
  pip install pandas openpyxl msoffcrypto-tool python-docx docx2pdf pywin32 pyinstaller pytest
  ```
- Node.js 18+ and npm
- [Inno Setup 6](https://jrsoftware.org/isdl.php) *(optional, if building via `BudgetApp.iss` instead of Electron Builder NSIS)*

## Running in Development Mode

From `app/`:

```bash
pip install pandas openpyxl msoffcrypto-tool python-docx docx2pdf pywin32
cd frontend
npm install
npm run desktop:dev
```

## Building the Standalone Windows Installer (`Setup.exe`)

### Option 1: PyInstaller + Electron Builder NSIS Installer

From `app/` in PowerShell:

```powershell
pyinstaller --noconfirm --clean backend.spec
cd frontend
npm install
npm run dist:win
```

Output installer: `app\frontend\dist\Budget Documentation System Setup 2.0.0.exe`

### Option 2: PyInstaller + Inno Setup 6 (`build_installer.ps1`)

From `app/` in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\build_installer.ps1
```

This runs:
1. **PyInstaller** (`pyinstaller --noconfirm --clean backend.spec`) → builds `dist\backend\desktop_api.exe`
2. **Vite + Electron Builder** (`npm run pack:dir`) → builds `frontend\dist\win-unpacked\` with the bundled PyInstaller backend and templates
3. **Inno Setup 6** (`ISCC.exe BudgetApp.iss`) → produces `installer_output\BudgetDocSystem_Setup.exe`

## Testing Without Installing

To test the packaged app cleanly in an isolated temporary folder without touching `%LOCALAPPDATA%\BudgetDocSystem\`:

```powershell
$env:BUDGET_APP_DATA_DIR = "$env:TEMP\BudgetDocFreshTest"
& ".\app\frontend\dist\win-unpacked\Budget Documentation System.exe"
```

## Running Automated Tests

From `app/`:

```bash
pytest -q tests/test_budget.py
```
