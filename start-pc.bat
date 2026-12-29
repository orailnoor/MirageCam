@echo off
rem Starts MirageCam on Windows. Options: --model nano  --port 8010  --local-only
setlocal
cd /d "%~dp0"
set CACTUS_TELEMETRY=0
set PYTHONUTF8=1
set HF_HUB_OFFLINE=1

fc /b requirements.txt .venv\installed.txt >nul 2>&1
if errorlevel 1 (
  echo Run setup-pc.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -W ignore -m app.server --model tiny --open %*
if errorlevel 1 (
  echo.
  echo MirageCam stopped. The message above says why.
  pause
  exit /b 1
)
