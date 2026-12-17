@echo off
chcp 65001 >nul
cd /d %~dp0
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\python -m PyInstaller --onefile --name FreefallPlus --collect-all faster_whisper --collect-all ctranslate2 app.py
echo Built: dist\FreefallPlus.exe  (speech model still downloads once on first run)
pause
