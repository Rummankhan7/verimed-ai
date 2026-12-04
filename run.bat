@echo off
REM Start VeriMed-AI (Windows). Run setup steps from README first.
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
