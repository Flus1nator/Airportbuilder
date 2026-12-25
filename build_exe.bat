@echo off
rem Baut dist\Airportbuilder\Airportbuilder.exe (gleicher Ablauf wie das GitHub-Release).
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller
python -m pip install -r requirements.txt
python -m PyInstaller --noconfirm --clean --onedir --windowed --name Airportbuilder --icon assets\airportbuilder.ico ^
  --add-data "airportbuilder\web;airportbuilder\web" ^
  --add-data "airportbuilder\data;airportbuilder\data" ^
  --collect-all webview ^
  --collect-all anthropic ^
  run_airportbuilder.py
if not exist dist\Airportbuilder\tools mkdir dist\Airportbuilder\tools
copy /y tools\README.txt dist\Airportbuilder\tools\ >nul
copy /y README.md dist\Airportbuilder\ >nul
echo Fertig: dist\Airportbuilder\Airportbuilder.exe
pause
