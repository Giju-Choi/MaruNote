@echo off
setlocal
cd /d "%~dp0.."

if exist "C:\msys64\mingw64\bin\gcc.exe" (
  set "PATH=C:\msys64\mingw64\bin;%PATH%"
)

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python 3.12+ is required on PATH to run installer\build_msix.py.
  echo Alternatively, extract MaruNote-MSIX-Stage-*.zip and run pack_msix.bat.
  exit /b 1
)

python installer\build_msix.py %*
if errorlevel 1 (
  echo [ERROR] MSIX build failed.
  exit /b 1
)

echo [OK] Completed MSIX build in dist\
exit /b 0
