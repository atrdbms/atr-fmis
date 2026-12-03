@echo off
REM One-time setup for Amrabad Tiger Reserve FMS on Windows Server.
REM Run from this folder in an Administrator Command Prompt.
cd /d "%~dp0"
where python >nul 2>nul || (echo Python is not installed. Install Python 3.11+ from python.org, tick "Add to PATH", then run this again. & pause & exit /b 1)
python -m venv venv || (pause & exit /b 1)
venv\Scripts\python -m pip install --upgrade pip
venv\Scripts\python -m pip install -r requirements.txt || (pause & exit /b 1)
if not exist config.ini copy config.example.ini config.ini
echo.
echo ============================================================
echo  Installed. Next steps:
echo   1. Edit config.ini  (folders to index, secret_key)
echo      New secret key:  venv\Scripts\python manage.py secret
echo   2. Create the first admin:  venv\Scripts\python manage.py adduser admin --admin
echo   3. Start the site:  run.bat
echo ============================================================
pause
