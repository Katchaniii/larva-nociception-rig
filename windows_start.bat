@echo off
rem Larva rig: opens the recording window. Updates itself to the latest version first.
set "LR=%LOCALAPPDATA%\LarvaRig"
set "PATH=%LR%\ffmpeg\bin;%PATH%"
if not exist "%LR%\venv\Scripts\python.exe" (
  echo Please run windows_setup.bat first.
  pause
  exit /b 1
)
"%LR%\venv\Scripts\python.exe" -X utf8 -I "%~dp0update.py"
"%LR%\venv\Scripts\python.exe" -X utf8 -I "%~dp0recorder.py" %*
if errorlevel 1 pause
