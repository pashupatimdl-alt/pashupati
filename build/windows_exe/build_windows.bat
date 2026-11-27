@echo off
setlocal enabledelayedexpansion

echo ==================================================
echo  TollXpert Smart Audit Bot - Windows EXE Builder
echo ==================================================

cd /d "%~dp0\..\.."

if not exist ".venv" (
    echo Creating Python virtual environment...
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"

echo Upgrading pip and installing dependencies...
python -m pip install --upgrade pip
pip install -r requirements.txt

echo Installing Playwright Chromium / Edge runtime support...
playwright install chromium

echo Generating application icon...
python build\windows_exe\make_icon.py

echo Running automated tests before packaging...
pytest -v
if errorlevel 1 (
    echo Tests failed. Aborting EXE build.
    exit /b 1
)

echo Building TollXpert_Smart_Audit_Bot.exe with PyInstaller...
pyinstaller --clean --noconfirm build\windows_exe\TollXpert_Smart_Audit_Bot.spec

if exist "dist\TollXpert_Smart_Audit_Bot.exe" (
    echo.
    echo BUILD SUCCESS: dist\TollXpert_Smart_Audit_Bot.exe
) else (
    echo Build failed: executable not found.
    exit /b 1
)
endlocal
