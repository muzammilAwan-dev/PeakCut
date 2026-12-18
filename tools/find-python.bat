@echo off
rem Used by the other .bat files in this folder (not meant to be run on its own).
rem Sets PY to a command that starts a working Python 3.8 or newer, whatever versions are installed.
rem The Microsoft Store shortcut is skipped because it is not a real Python. Which version the project needs is
rem decided later by tools\pyenv.py, which can install a suitable one.
set "PY="
for %%C in ("py -3" "python" "python3") do (
  if not defined PY (
    %%~C -c "import sys;sys.exit(0 if sys.version_info>=(3,8) else 1)" >nul 2>nul && set "PY=%%~C"
  )
)
if not defined PY (
  echo.
  echo No Python was found. Install any recent Python from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH". These scripts will then pick, and if needed add, the right version.
  exit /b 1
)
exit /b 0
