@echo off
chcp 65001 >nul
cd /d %~dp0
echo Freefall Plus Windows - install
where python >nul 2>nul || (echo Python not found. Install Python 3.11+ from python.org, tick "Add to PATH", then rerun. & pause & exit /b 1)
python -m venv .venv || (echo venv failed & pause & exit /b 1)
.venv\Scripts\python -m pip install --upgrade pip || (echo pip failed & pause & exit /b 1)
.venv\Scripts\python -m pip install -r requirements.txt || (echo install failed & pause & exit /b 1)
echo.
echo Downloading speech model large-v3-turbo once (~1.6GB, best Arabic dialects + all languages)...
.venv\Scripts\python -c "from faster_whisper import WhisperModel; WhisperModel('large-v3-turbo', device='cpu', compute_type='int8')" || (echo model download failed - check internet and rerun install.bat & pause & exit /b 1)
echo Done. Model ready, works offline. Replies are written on screen, not spoken.
echo Next: connect-brain.bat --provider antigravity   then   run-overlay.bat
pause
