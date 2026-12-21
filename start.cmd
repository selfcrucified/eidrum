@echo off
setlocal
cd /d "%~dp0"
set "HEXAI_VOSK_MODEL=K:\HEXAI_VOICE\vosk-model-small-ru-0.22"
if not exist ".venv\Scripts\python.exe" (
  echo HEXAI virtual environment not found.
  echo Create it with: python -m venv .venv
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m hxai --desktop --data-dir "%~dp0data"
if errorlevel 1 (
  echo Native window failed. Starting HEXAI in the browser instead...
  ".venv\Scripts\python.exe" -m hxai --data-dir "%~dp0data"
)
