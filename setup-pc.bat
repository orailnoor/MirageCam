@echo off
rem One-time setup for Windows. Safe to run again, for example after "git pull".
setlocal
cd /d "%~dp0"
set CACTUS_TELEMETRY=0
set HF_HUB_DISABLE_SYMLINKS_WARNING=1
set PYTHONUTF8=1
set PY=.venv\Scripts\python.exe

if not exist "%PY%" (
  echo Creating the Python environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
if not exist "%PY%" (
  echo Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/
  goto failed
)
echo Installing packages...
"%PY%" -m pip install -q --disable-pip-version-check -r requirements.txt || goto failed
echo Downloading the AI models...
"%PY%" -W ignore -m app.setup_models || goto failed
copy /y requirements.txt .venv\installed.txt >nul
echo.
echo Setup is finished. Start MirageCam with start-pc.bat
pause
exit /b 0

:failed
echo.
echo Setup did not finish. The message above says why.
pause
exit /b 1
