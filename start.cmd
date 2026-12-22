@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo EIDRUM virtual environment not found.
  echo Create it with: python -m venv .venv
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m eidrum --desktop --data-dir "%~dp0data"
if errorlevel 1 (
  echo Native window failed. Starting EIDRUM in the browser instead...
  ".venv\Scripts\python.exe" -m eidrum --data-dir "%~dp0data"
)
