@echo off
cd /d "%~dp0"
python -m airportbuilder %*
if errorlevel 1 pause
