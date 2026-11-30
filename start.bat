@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python 3 is required. Install Python 3.12 or newer, then run this file again.
  pause
  exit /b 1
)

python -c "import aiohttp" >nul 2>nul
if errorlevel 1 (
  echo The server dependency is missing.
  echo Install it by running: python -m pip install -r requirements.txt
  pause
  exit /b 1
)

python server.py
if errorlevel 1 (
  echo The Garage Workshop server stopped with an error.
  pause
)
