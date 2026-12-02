@echo off
cd /d "%~dp0"
if not exist "runtime\engine-runtime\engine.exe" goto setup
if not exist ".venv\Scripts\pythonw.exe" goto setup
start "" ".venv\Scripts\pythonw.exe" -B -X utf8 "app\app.py"
exit /b 0

:setup
echo Run Setup.cmd first. See README.md.
pause
exit /b 1
