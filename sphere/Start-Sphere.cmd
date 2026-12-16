@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0serve.py" %*
    goto :end
)
py -3 --version >nul 2>&1
if not errorlevel 1 (
    py -3 "%~dp0serve.py" %*
    goto :end
)
python --version >nul 2>&1
if not errorlevel 1 (
    python "%~dp0serve.py" %*
    goto :end
)
echo Python 3 is needed to start the local sphere server.
echo Install Python from https://www.python.org/downloads/ and try again.
pause
exit /b 1
:end
if errorlevel 1 pause
