@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "VENV_PY=CivitAI_Image_grabber_upstream\.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [ERROR] Virtual environment not found: %VENV_PY%
    echo Run Запустить_приложение.bat first to initialize Python 3.12 venv.
    pause
    exit /b 1
)
"%VENV_PY%" app_qml.py
