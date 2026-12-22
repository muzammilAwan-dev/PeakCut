@echo off
setlocal
cd /d "%~dp0.."
echo Building the portable ViralCut zip. This needs internet and takes a few minutes.
where python >nul 2>&1 || (echo Python was not found. Install Python 3.13 from python.org first. & pause & exit /b 1)
python tools\pyenv.py ensure
if errorlevel 1 (echo Could not set up Python. & pause & exit /b 1)
.venv\Scripts\python.exe tools\build_portable.py
if errorlevel 1 (echo The build stopped. Read the message above. & pause & exit /b 1)
echo.
echo Done. The zip is in the dist folder.
pause
