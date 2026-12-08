@echo off
chcp 65001 >nul
cd /d "%~dp0Sadece Çeviri"
python ng_app.py
pause
