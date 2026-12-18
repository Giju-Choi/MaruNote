@echo off
setlocal EnableExtensions
pushd "%~dp0"
if exist "main.py" goto :root_ok
if exist "..\main.py" cd ..
if not exist "main.py" goto :err_root
:root_ok

if exist ".venv\Scripts\python.exe" goto :check_deps

set "PY_CMD="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if "%ERRORLEVEL%"=="0" set "PY_CMD=py -3"
if defined PY_CMD goto :create_venv

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if "%ERRORLEVEL%"=="0" set "PY_CMD=python"
if defined PY_CMD goto :create_venv

for %%P in ("%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" "%LOCALAPPDATA%\Programs\Python\Python310\python.exe") do call :try_py %%P
if defined PY_CMD goto :create_venv

echo [Maru Note] Python 3.10+ not found.
popd >nul 2>&1
exit /b 2

:try_py
if defined PY_CMD goto :eof
if not exist %1 goto :eof
%~1 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if "%ERRORLEVEL%"=="0" set "PY_CMD="%~1""
goto :eof

:create_venv
echo [Maru Note] Creating .venv virtual environment...
%PY_CMD% -m venv .venv
if errorlevel 1 goto :err_pip

:check_deps
".venv\Scripts\python.exe" -c "import PySide6, PySide6.QtSvg, PySide6.QtNetwork, markdown, bs4, pymupdf, docx" >nul 2>&1
if "%ERRORLEVEL%"=="0" goto :ok

echo [Maru Note] Installing dependencies from requirements.txt...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :err_pip

:ok
echo [Maru Note] Environment is ready.
popd >nul 2>&1
exit /b 0

:err_root
echo [Maru Note] Could not locate main.py.
popd >nul 2>&1
exit /b 1

:err_pip
echo [Maru Note] Failed to install required Python packages.
popd >nul 2>&1
exit /b 3
