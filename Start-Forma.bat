@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -c "import fastapi,uvicorn,pandas,duckdb,sqlalchemy,multipart,openpyxl,numpy" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto fail
)
if not exist "frontend\dist\index.html" (
    call npm.cmd --prefix frontend ci
    if errorlevel 1 goto fail
    call npm.cmd --prefix frontend run build
    if errorlevel 1 goto fail
)
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }" >nul 2>&1
".venv\Scripts\python.exe" run.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Khong khoi dong duoc Forma BI. Xem loi phia tren va huong dan README.md.
pause
exit /b 1
