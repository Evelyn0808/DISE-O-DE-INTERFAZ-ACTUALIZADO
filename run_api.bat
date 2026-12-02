@echo off
title SEGURIDAD SOS - Servidor Localhost (Flask + OpenCV + MediaPipe)
cd /d "%~dp0"

echo ============================================================
echo   SEGURIDAD SOS - Tu tranquilidad empieza aqui
echo   Servidor Web: http://localhost:5000
echo   Base de Datos: PostgreSQL (12 tablas originales)
echo ============================================================
echo.

start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:5000"

where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    py api_server.py
    goto end
)

if exist "C:\Users\hp\AppData\Local\Programs\Python\Python310\python.exe" (
    "C:\Users\hp\AppData\Local\Programs\Python\Python310\python.exe" api_server.py
    goto end
)

where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    python api_server.py
    goto end
)

echo [ERROR] No se encontro Python instalado en el sistema.

:end
echo.
pause
