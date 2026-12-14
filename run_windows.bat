@echo off
setlocal EnableExtensions

cd /d "%~dp0"

if not exist "backend\.venv-win\Scripts\python.exe" (
    echo Creating Windows virtual environment and installing dependencies...
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.12 -m venv "backend\.venv-win" 2>nul || py -m venv "backend\.venv-win"
    ) else (
        python -m venv "backend\.venv-win"
    )
    "backend\.venv-win\Scripts\python.exe" -m pip install --upgrade pip || exit /b 1
    "backend\.venv-win\Scripts\python.exe" -m pip install -r "backend\requirements-windows.txt" || exit /b 1
)

echo Launching DocuGrid Studio offline...
"backend\.venv-win\Scripts\python.exe" "backend\desktop_app.py" %*
