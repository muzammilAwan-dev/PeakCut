@echo off
rem Collects what Claude needs to run and test this project in its offline sandbox, and splits it into zip parts
rem that are each under the 30 MB upload limit. Works with whatever Python you have (3.8 or newer) and needs internet.
rem
rem   claude-pack.bat                 Python packages (Linux build): needed to run the app and tests there
rem   claude-pack.bat model           the English speech model (about 480 MB, many parts; only if asked)
rem   claude-pack.bat files a.txt b.mp4   any files or folders you name (a short sample video, a log)
rem   claude-pack.bat wheels --py 3.12    when the sandbox's Python changes (or edit tools\sandbox.json)
rem
rem The zip parts are written to the claude-pack folder next to the project. Upload all of them.
setlocal
cd /d "%~dp0\.."
call "%~dp0find-python.bat" || (pause & exit /b 1)
if "%~1"=="" (%PY% tools\claude_pack.py wheels) else (%PY% tools\claude_pack.py %*)
if errorlevel 1 (
  echo.
  echo Something went wrong. Copy the text above and send it to Claude.
  pause
  exit /b 1
)
if exist claude-pack start "" claude-pack
pause
