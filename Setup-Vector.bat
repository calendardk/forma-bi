@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -m pip install -r requirements-vector.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -c "from backend.rag import MODEL; from sentence_transformers import SentenceTransformer; SentenceTransformer(MODEL, device='cpu'); print('Vector model ready. Restart Forma BI.')"
if errorlevel 1 goto fail
pause
exit /b 0
:fail
echo Khong tai duoc mo hinh. Forma BI van co the chay voi BM25.
pause
exit /b 1
