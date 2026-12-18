@echo off
setlocal EnableExtensions
pushd "%~dp0"
if errorlevel 1 goto :err_dir

if exist ".venv\Scripts\python.exe" goto :check_deps

set "PY_CMD="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if "%ERRORLEVEL%"=="0" set "PY_CMD=py -3"
if defined PY_CMD goto :create_venv

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if "%ERRORLEVEL%"=="0" set "PY_CMD=python"
if defined PY_CMD goto :create_venv

echo [Maru Note] Python 3.10 or higher was not found.
echo Please install Python 3.10+ from https://www.python.org/downloads/ (check "Add Python to PATH").
goto :fail

:create_venv
echo [Maru Note] Creating virtual environment (.venv)...
%PY_CMD% -m venv .venv
if errorlevel 1 goto :err_venv

:check_deps
".venv\Scripts\python.exe" -c "import PySide6, PySide6.QtSvg, PySide6.QtNetwork, markdown, bs4, pymupdf, docx" >nul 2>&1
if "%ERRORLEVEL%"=="0" goto :launch

echo [Maru Note] Installing required packages...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :err_pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :err_pip

:launch
if exist ".venv\Scripts\pythonw.exe" goto :launch_w
".venv\Scripts\python.exe" main.py %*
if errorlevel 1 goto :err_app
popd
exit /b 0

:launch_w
start "" ".venv\Scripts\pythonw.exe" main.py %*
popd
exit /b 0

:err_dir
echo [Maru Note] Failed to switch to script directory: "%~dp0"
goto :fail

:err_venv
echo [Maru Note] Failed to create .venv virtual environment.
goto :fail

:err_pip
echo [Maru Note] Failed to install dependencies from requirements.txt.
goto :fail

:err_app
echo [Maru Note] Maru Note exited with an error. Check maru_note_error.log if present.
goto :fail

:fail
popd >nul 2>&1
pause
exit /b 1
