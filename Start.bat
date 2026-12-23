@echo off
cd /d "%~dp0"
python -c "import webview, PIL, certifi" 2>nul || (
  echo Installiere benoetigte Pakete ^(einmalig^) ...
  python -m pip install --user -r requirements.txt
)
python -m airportbuilder %*
if errorlevel 1 pause
