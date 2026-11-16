@echo off
title Build PDF to JPG Converter
cd /d "%~dp0"

echo ==============================================
echo   Building "PDF to JPG Converter.exe"
echo ==============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed.
    echo Download it from https://www.python.org/downloads/
    echo IMPORTANT: tick "Add python.exe to PATH" during install, then run this file again.
    pause
    exit /b 1
)

echo [1/3] Installing required packages...
python -m pip install --upgrade pip >nul
python -m pip install pymupdf tkinterdnd2 pyinstaller
if errorlevel 1 (
    echo [ERROR] Package install failed. Check your internet connection.
    pause
    exit /b 1
)

echo.
echo [2/3] Building the .exe (this takes 1-2 minutes)...
python -m PyInstaller --noconfirm --onefile --windowed ^
    --name "PDF to JPG Converter" ^
    --collect-all tkinterdnd2 ^
    pdf_to_jpg.py
if errorlevel 1 (
    echo [ERROR] Build failed.
    pause
    exit /b 1
)

echo.
echo [3/3] Cleaning up...
rmdir /s /q build >nul 2>nul
del /q "PDF to JPG Converter.spec" >nul 2>nul
move /y "dist\PDF to JPG Converter.exe" . >nul
rmdir /s /q dist >nul 2>nul

echo.
echo ==============================================
echo   DONE!  "PDF to JPG Converter.exe" is ready
echo   in this folder. You can copy it anywhere.
echo ==============================================
pause
