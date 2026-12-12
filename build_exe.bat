@echo off
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name Airportbuilder airportbuilder\__main__.py
echo Fertig: dist\Airportbuilder.exe
pause
