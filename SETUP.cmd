@echo off
setlocal
cd /d "%~dp0"
echo Setting up cutline in its own folder. Internet is needed for first installation.
where ffmpeg >nul 2>nul || goto missing
where ffprobe >nul 2>nul || goto missing
set "CUTLINE_IGNORE_LOCAL_WHEELS=1"
if exist ".venv\Scripts\python.exe" goto install
python -c "import sys; assert sys.version_info[:2]==(3,12)" >nul 2>nul
if errorlevel 1 goto usepy
python -m venv .venv || goto failed
goto install
:usepy
py -3.12 -m venv .venv || goto failed
:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
".venv\Scripts\python.exe" -m pip check || goto failed
".venv\Scripts\python.exe" engine\bootstrap.py || goto failed
echo Ready. Double click START.cmd to launch.
pause
exit /b 0
:missing
echo Please install FFmpeg with ffprobe and add both to PATH.
:failed
echo Setup stopped. Check Python 3.12 and the instructions in README.md.
pause
exit /b 1
