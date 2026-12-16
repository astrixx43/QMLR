@echo off
cd /d "%~dp0"
py -3 "%~dp0python-player\portable_demo.py" %*
if errorlevel 1 pause
