@echo off
setlocal
cd /d "%~dp0"
py -3.13 --version >nul 2>&1
if not errorlevel 1 (
    py -3.13 -m venv "%~dp0.venv"
) else (
    py -3 -m venv "%~dp0.venv"
)
if errorlevel 1 goto :failed
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto :failed
echo MuJoCo is ready. Open Start-Sphere.cmd to start the webpage.
pause
exit /b 0
:failed
echo Setup did not finish. Check the messages above, your Python installation, and Internet connection.
pause
exit /b 1
