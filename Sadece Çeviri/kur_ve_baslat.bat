@echo off
chcp 65001 >nul
title Manuel Çeviri - Otomatik Kurulum

echo.
echo ╔══════════════════════════════════════════════════════╗
echo ║     Manuel Ceviri + NiceGUI - Otomatik Kurulum      ║
echo ╚══════════════════════════════════════════════════════╝
echo.

REM ── Python kurulu mu kontrol et ──────────────────────────
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [HATA] Python bulunamadi!
    echo.
    echo  Python 3.11+ indirip kurun:
    echo  https://www.python.org/downloads/
    echo.
    echo  KURULUM SIRASINDA "Add Python to PATH" secenegini
    echo  ISARETLEMEYI unutmayin!
    echo.
    pause
    start https://www.python.org/downloads/
    exit /b 1
)

echo [OK] Python bulundu:
python --version
echo.

REM ── pip güncelle ─────────────────────────────────────────
echo [..] pip guncelleniyor...
python -m pip install --upgrade pip --quiet
echo [OK] pip guncellendi
echo.

REM ── Paketleri kur ────────────────────────────────────────
echo [..] Gerekli paketler yukleniyor...
echo      (nicegui, fastapi, colorama, requests, tqdm, pysubs2...)
echo.

cd /d "%~dp0"
python -m pip install -r requirements.txt

if %errorlevel% neq 0 (
    echo.
    echo [HATA] Paket yuklemesi basarisiz!
    echo Lutfen internet baglantinizi kontrol edin.
    pause
    exit /b 1
)

echo.
echo ╔══════════════════════════════════════════════════════╗
echo ║              KURULUM TAMAMLANDI!                     ║
echo ║                                                      ║
echo ║  Simdi baslat_nicegui.bat ile arayuzu acabilirsiniz  ║
echo ╚══════════════════════════════════════════════════════╝
echo.

set /p choice="NiceGUI arayuzunu simdi ac? (E/H): "
if /i "%choice%"=="E" (
    start "" "%~dp0baslat_nicegui.bat"
)

pause
