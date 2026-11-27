# TollXpert Smart Audit Bot

Windows desktop automation assistant for authorized TollXpert **Version 3.0.0.2** transaction auditing over Microsoft Edge.

---

## Key Features

- **Microsoft Edge Integration**:
  - Dedicated persistent Edge automation profile (keeps your login session cleanly separated without modifying your default browser config).
  - Optional CDP attachment (`--remote-debugging-port=9222`) to an existing debugging Edge session.
  - Never stores passwords, cookies, or session tokens in logs or SQLite.
- **Screen & Control Detection**:
  - Extracts Transaction Details, AVC Details, WIM Details, and Audit button states using Playwright DOM inspection + OpenCV HSV color verification + optional Tesseract OCR fallback.
  - Interactive **Button Calibration** tab to mark `AVC Class`, `TC Class`, `Fake Violation`, `Confirm`, `Previous`, and `Next` regions across screen resolutions and zoom levels.
- **Safe Core Audit Engine**:
  - Priority order (configurable): `AVC Class` → `TC Class` → `Fake Violation`.
  - Pauses automatically when multiple action buttons are green, confidence is below threshold, an unknown popup appears, the session expires, or network connectivity drops.
  - Popup handling:
    - `"Do you want to convert into cash transaction?"` → clicks **NO**.
    - Exact Fake Violation confirmation → clicks **YES**.
    - Unknown / Error / Session Expired popups → pauses safely and alerts operator.
  - **Transaction Verification & Idempotency**: Locks each transaction number before acting, blocks repeated Confirm clicks, and checks post-Confirm transaction advancement before logging `SUCCESS`.
- **Execution Modes**:
  - **Mode A — Dry Run**: Inspects and simulates decisions without clicking.
  - **Mode B — Assisted Audit**: Selects the class and handles verified popups, then pauses for explicit operator **Approve Confirm**.
  - **Mode C — Automatic Audit**: Full hands-free execution (requires explicit operator authorization checkbox).
- **SQLite Audit Database & Reports**:
  - Tables: `audit_sessions`, `transaction_logs`, `action_logs`, `error_logs`, `application_settings`.
  - Filterable history view + styled `.xlsx` and `.csv` exports.

---

## Project Structure

```text
tollxpert_smart_audit/
├── main.py
├── requirements.txt
├── README.md
├── config/
│   ├── settings.py
│   └── selectors.py
├── browser/
│   ├── edge_manager.py
│   ├── playwright_client.py
│   └── page_detector.py
├── detection/
│   ├── button_detector.py
│   ├── color_detector.py
│   ├── popup_detector.py
│   ├── ocr_engine.py
│   └── transaction_reader.py
├── audit/
│   ├── audit_engine.py
│   ├── decision_engine.py
│   ├── transaction_verifier.py
│   └── popup_handler.py
├── database/
│   ├── db_manager.py
│   └── models.py
├── gui/
│   ├── main_window.py
│   ├── dashboard.py
│   ├── settings_window.py
│   ├── logs_window.py
│   ├── calibration_window.py
│   └── theme.py
├── reports/
│   └── excel_export.py
├── tests/
│   ├── mock_tollxpert_page.html
│   └── test_*.py
├── assets/
│   ├── icons/
│   └── screenshots/
└── build/
    └── windows_exe/
        ├── build_windows.bat
        ├── TollXpert_Smart_Audit_Bot.spec
        └── make_icon.py
```

---

## Setup & Running (Python 3.12+)

1. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   ```
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   playwright install chromium
   ```
3. *(Optional)* Install Tesseract OCR on Windows (`C:\Program Files\Tesseract-OCR\tesseract.exe`) if OCR fallback is needed.
4. Launch the desktop app:
   ```powershell
   python main.py
   ```

---

## Operator Workflow

1. Launch **TollXpert Smart Audit Bot**.
2. Enter your TollXpert LAN/IP URL (e.g. `http://192.168.1.100`) and click **CONNECT EDGE**.
3. Log in manually inside the opened Microsoft Edge window and navigate to **Audit Transaction**.
4. Click **Inspect DOM** and **TEST DETECTION** to verify live selector alignment with your TollXpert build (customize selectors in **Settings** or regions in **Button Calibration** if needed).
5. Run **DRY RUN** first, then **ASSISTED AUDIT**, and only enable **AUTOMATIC AUDIT** after explicit authorization.

---

## Automated Tests

Run the full unit and mock-page integration test suite:

```bash
pytest -v
```

> **Note on Live Compatibility**: Integration tests validate the full browser, CV, popup, verification, and SQLite pipeline against `tests/mock_tollxpert_page.html` modeled on TollXpert v3.0.0.2. Always run **Inspect DOM** and **DRY RUN** against your live LAN TollXpert server before enabling Assisted or Automatic mode.

---

## Windows 10/11 EXE Packaging

### Option A: Automated GitHub Actions Build (Recommended if building from macOS/Linux)

A workflow is included at `.github/workflows/build_windows_exe.yml`.
1. Push this project to a GitHub repository (`main` branch, or run manually from the **Actions** tab).
2. GitHub's `windows-latest` runner automatically runs `pytest -v` and compiles `TollXpert_Smart_Audit_Bot.exe` using PyInstaller.
3. Download **`TollXpert_Smart_Audit_Bot-Windows-EXE`** from the workflow run's **Artifacts** section (or push a tag like `v1.0.0` to create a GitHub Release with the `.exe` attached).

### Option B: Local Windows 10/11 Build

On a Windows 10/11 machine with Python 3.12+ installed, run:

```bat
build\windows_exe\build_windows.bat
```

This generates `dist\TollXpert_Smart_Audit_Bot.exe` with no console window, bundled icon, SQLite persistence (`%LOCALAPPDATA%\TollXpertSmartAuditBot` when frozen), and settings storage.
