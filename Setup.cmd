@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.13 -m venv .venv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -X utf8 setup_lingyan.py %*
if errorlevel 1 goto failed
echo.
echo Setup complete. Double-click Launch.cmd.
pause
exit /b 0

:failed
echo.
echo Setup failed. Check the message above and see README.md.
pause
exit /b 1
