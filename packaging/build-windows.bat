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

python packaging\build_installer.py
if errorlevel 1 exit /b 1

python packaging\smoke_installer.py
if errorlevel 1 exit /b 1

echo.
echo Versioned NEXUS installer and checksum are ready under dist\.
endlocal
