@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  set "CUTLINE_IGNORE_LOCAL_WHEELS=1"
  ".venv\Scripts\python.exe" -B launch.py %*
) else (
  where python >nul 2>nul
  if errorlevel 1 goto fallback
  python -B launch.py %*
)
if errorlevel 1 goto fail
exit /b 0
:fallback
py -3.12 -B launch.py %*
if not errorlevel 1 exit /b 0
:fail
echo Check the message above. Run SETUP.cmd if this is a new installation.
pause
exit /b 1
