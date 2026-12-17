@echo off
chcp 65001 >nul
cd /d %~dp0
if exist .venv\Scripts\python.exe (.venv\Scripts\python setup_brain.py %*) else (python setup_brain.py %*)
pause
