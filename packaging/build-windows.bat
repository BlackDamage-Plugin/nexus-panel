@echo off
setlocal
cd /d "%~dp0.."

python packaging\validate_build_inputs.py
if errorlevel 1 exit /b 1

python -m pip install --upgrade pip
if errorlevel 1 exit /b 1

python -m pip install -r requirements_full.txt
if errorlevel 1 exit /b 1

python -m pip install "pyinstaller>=6.0,<7"
if errorlevel 1 exit /b 1

python -m PyInstaller --noconfirm --clean packaging\nexus.spec
if errorlevel 1 exit /b 1

python packaging\smoke_frozen.py
if errorlevel 1 exit /b 1

echo.
echo Build complete: dist\NEXUS\NEXUS.exe
endlocal
