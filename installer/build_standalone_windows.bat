@echo off
setlocal EnableExtensions
pushd "%~dp0.."
if errorlevel 1 exit /b 1
if not exist ".venv\Scripts\python.exe" call "installer\setup_env.bat"
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m PyInstaller --noconfirm "installer\MaruNote.spec"
if errorlevel 1 goto :fail
echo [Maru Note] Built dist\MaruNote.exe successfully.
popd >nul 2>&1
exit /b 0

:fail
echo [Maru Note] Standalone build failed. Make sure pyinstaller is installed.
popd >nul 2>&1
exit /b 1
