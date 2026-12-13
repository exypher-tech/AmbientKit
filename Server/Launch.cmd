@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto check
where py >nul 2>nul
if errorlevel 1 (
  python -m venv .venv || goto fail
) else (
  py -3 -m venv .venv || goto fail
)
:check
"%PY%" -c "import sys;sys.exit(sys.version_info < (3,11))" || goto fail
fc /b requirements.txt .venv\installed.txt >nul 2>nul
if not errorlevel 1 goto launch
set "TEMP=%CD%\.venv"
set "TMP=%TEMP%"
"%PY%" -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt || goto fail
copy /y requirements.txt .venv\installed.txt >nul || goto fail
:launch
"%PY%" ambientkit.py || goto fail
exit /b 0
:fail
echo AmbientKit failed. Check the messages above and install 64-bit Python 3.11+ with Tk.
pause
exit /b 1
