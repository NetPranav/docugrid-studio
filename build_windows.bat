@echo off
setlocal EnableExtensions EnableDelayedExpansion

cd /d "%~dp0"
echo ============================================================
echo  DocuGrid Studio - Offline Windows Desktop Builder
echo ============================================================

REM 1. Locate Python 3.10 - 3.13
set "PY_CMD="
for %%V in (3.12 3.11 3.13 3.10) do (
    py -%%V --version >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=py -%%V"
        goto :found_python
    )
)

python --version >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=python"
    goto :found_python
)

echo [ERROR] Python 3.10 - 3.13 not found. Please install Python 3.12 for Windows.
exit /b 1

:found_python
echo [1/6] Using Python: %PY_CMD%
%PY_CMD% --version

REM 2. Ensure frontend\dist exists (uses pre-built bundle if present)
if not exist "frontend\dist\index.html" (
    echo [2/6] frontend\dist missing - building frontend via npm...
    where npm >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] frontend\dist\index.html is missing and npm is not installed.
        exit /b 1
    )
    pushd frontend
    call npm install || exit /b 1
    call npm run build || exit /b 1
    popd
) else (
    echo [2/6] Using bundled frontend\dist\index.html
)

REM 3. Create Windows build venv and install dependencies
if not exist "backend\.venv-win\Scripts\python.exe" (
    echo [3/6] Creating backend\.venv-win...
    %PY_CMD% -m venv "backend\.venv-win" || exit /b 1
) else (
    echo [3/6] Using existing backend\.venv-win
)

set "VENV_PY=backend\.venv-win\Scripts\python.exe"
"%VENV_PY%" -m pip install --upgrade pip || exit /b 1
"%VENV_PY%" -m pip install -r "backend\requirements-windows.txt" || exit /b 1

REM 4. Build standalone offline Windows application via PyInstaller
echo [4/6] Building dist\DocuGridStudio\DocuGridStudio.exe...
if exist "dist\DocuGridStudio" rmdir /s /q "dist\DocuGridStudio"
if exist "build\DocuGridStudio" rmdir /s /q "build\DocuGridStudio"
"%VENV_PY%" -m PyInstaller --noconfirm --clean "windows\DocuGridStudio.spec" || exit /b 1

REM 5. Run offline self-test on compiled executable
echo [5/6] Running offline self-test on DocuGridStudio.exe...
start /wait "" "dist\DocuGridStudio\DocuGridStudio.exe" --self-test
if errorlevel 1 (
    echo [ERROR] DocuGridStudio.exe --self-test failed! Check %LOCALAPPDATA%\DocuGridStudio\runtime\docugrid.log
    exit /b 1
)

REM 6. Package portable offline ZIP
echo [6/6] Packaging dist\DocuGridStudio-Windows-Offline.zip...
if exist "dist\DocuGridStudio-Windows-Offline.zip" del /f /q "dist\DocuGridStudio-Windows-Offline.zip"
powershell -NoProfile -Command "Compress-Archive -Path 'dist\DocuGridStudio' -DestinationPath 'dist\DocuGridStudio-Windows-Offline.zip' -Force" || exit /b 1

echo.
echo ============================================================
echo  BUILD COMPLETE!
echo  Run offline app:   dist\DocuGridStudio\DocuGridStudio.exe
echo  Browser fallback:  dist\DocuGridStudio\DocuGridStudio.exe --browser
echo  Portable ZIP:      dist\DocuGridStudio-Windows-Offline.zip
echo ============================================================
exit /b 0
