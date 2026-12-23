@echo off
setlocal
cd /d "%~dp0"
title pdf2zh

set "PY="
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo [pdf2zh] Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [pdf2zh] Creating virtual environment in .venv ...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [pdf2zh] Failed to create virtual environment.
    pause
    exit /b 1
  )
)
set "VPY=.venv\Scripts\python.exe"

if not exist ".venv\.deps-ok" (
  echo [pdf2zh] Installing dependencies, this only happens on the first run ...
  "%VPY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [pdf2zh] Failed to install dependencies. Check your network and try again.
    pause
    exit /b 1
  )
  type nul > ".venv\.deps-ok"
)

"%VPY%" scripts\sync_vendor.py
if errorlevel 1 (
  echo [pdf2zh] Failed to sync vendor/pdf2zh.
  pause
  exit /b 1
)

echo [pdf2zh] Starting local web UI at http://127.0.0.1:11224/
echo [pdf2zh] Press Ctrl+C to stop.
"%VPY%" -m ui.app %*
if errorlevel 1 pause
endlocal