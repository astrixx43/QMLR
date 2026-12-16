@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0presentation_server.py" %*
    goto :end
)
py -3 --version >nul 2>&1
if not errorlevel 1 (
    py -3 "%~dp0presentation_server.py" %*
    goto :end
)
python --version >nul 2>&1
if not errorlevel 1 (
    python "%~dp0presentation_server.py" %*
    goto :end
)
echo Python 3 is needed to open the presentation with its live simulations.
pause
exit /b 1
:end
set "launcher_exit=%errorlevel%"
if not "%launcher_exit%"=="0" pause
exit /b %launcher_exit%
