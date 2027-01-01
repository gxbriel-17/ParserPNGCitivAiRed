@echo off
setlocal
set "APP_DIR=%~dp0"
set "REPO_DIR=%APP_DIR%CivitAI_Image_grabber_upstream"
set "VENV_PY=%REPO_DIR%\.venv\Scripts\python.exe"

if exist "%REPO_DIR%\.venv\Scripts\pythonw.exe" (
  start "" "%REPO_DIR%\.venv\Scripts\pythonw.exe" "%APP_DIR%civitai_gui.py"
) else (
  start "Civitai Gallery Downloader (Tkinter)" "%VENV_PY%" "%APP_DIR%civitai_gui.py"
)
