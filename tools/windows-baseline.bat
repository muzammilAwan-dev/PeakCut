@echo off
rem Runs the project's tests on THIS Windows computer and saves everything printed into baseline-windows.txt.
rem It does not assume any Python version: tools\pyenv.py finds the Pythons you have, works out which ones can install
rem the pinned packages, uses the newest that fits, and offers to install one (for you only, signature checked) if none does.
rem   windows-baseline.bat          asks before installing anything
rem   windows-baseline.bat --yes    installs a suitable Python without asking
rem Attach baseline-windows.txt when you talk to Claude.
setlocal
cd /d "%~dp0\.."
call "%~dp0find-python.bat" || (pause & exit /b 1)
%PY% tools\baseline.py %*
set "RC=%ERRORLEVEL%"
echo.
echo Saved to %CD%\baseline-windows.txt
pause
exit /b %RC%
