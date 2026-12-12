@echo off
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller
python -m pip install -r requirements.txt
python -m PyInstaller --noconfirm --onefile --windowed --name Airportbuilder --add-data "airportbuilder\web;airportbuilder\web" airportbuilder\__main__.py
echo Fertig: dist\Airportbuilder.exe
pause
