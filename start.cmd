@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo EIDRUM virtual environment not found.
  echo Create it with: python -m venv .venv
  pause
  exit /b 1
)
if exist "data\mobile-bridge.json" (
  ".venv\Scripts\python.exe" -m mobile.open_desktop
  if not errorlevel 1 exit /b 0
  schtasks /query /tn "HX Bureau EIDRUM Mobile" >nul 2>&1
  if not errorlevel 1 (
    schtasks /run /tn "HX Bureau EIDRUM Mobile" >nul 2>&1
    ".venv\Scripts\python.exe" -m mobile.open_desktop --wait 20
    if not errorlevel 1 exit /b 0
    echo EIDRUM Mobile host is unavailable. Check data\mobile-bridge.log.
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m eidrum --desktop --data-dir "%~dp0data"
if errorlevel 1 (
  echo Native window failed. Starting EIDRUM in the browser instead...
  ".venv\Scripts\python.exe" -m eidrum --data-dir "%~dp0data"
)
