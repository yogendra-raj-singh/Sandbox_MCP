@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 goto use_launcher

where python >nul 2>nul
if errorlevel 1 goto no_python

python -m venv ".venv"
if errorlevel 1 goto setup_failed
goto install_dependencies

:use_launcher
py -3 -m venv ".venv"
if errorlevel 1 goto setup_failed

:install_dependencies
".venv\Scripts\python.exe" -m pip install psutil
if errorlevel 1 goto setup_failed

echo.
echo Setup completed successfully.
pause
exit /b 0

:no_python
echo Python 3 was not found. Install Python 3 and try again.
goto setup_failed

:setup_failed
echo.
echo Setup failed. Check the error above and try again.
pause
exit /b 1
