@echo off
title SEGURIDAD SOS - App Movil (Kivy puro)
cd /d "%~dp0"

echo ============================================================
echo   SEGURIDAD SOS - App Movil (Kivy puro)
echo   Conectando con servidor local: http://localhost:5000
echo ============================================================
echo.

where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    py main.py
    goto end
)

if exist "C:\Users\hp\AppData\Local\Programs\Python\Python310\python.exe" (
    "C:\Users\hp\AppData\Local\Programs\Python\Python310\python.exe" main.py
    goto end
)

where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    python main.py
    goto end
)

echo [ERROR] No se pudo encontrar el ejecutable de Python.

:end
echo.
pause
