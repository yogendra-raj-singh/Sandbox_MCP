@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Dependencies are not set up yet. Run setup.bat first.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -c "import psutil" >nul 2>nul
if errorlevel 1 (
    echo psutil is missing. Run setup.bat to install the dependencies.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" main.py
set "APP_EXIT_CODE=%ERRORLEVEL%"
if not "%APP_EXIT_CODE%"=="0" (
    echo.
    echo The application exited with an error.
    pause
)
exit /b %APP_EXIT_CODE%
