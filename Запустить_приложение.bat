@echo off
setlocal
set "APP_DIR=%~dp0"
set "REPO_DIR=%APP_DIR%CivitAI_Image_grabber_upstream"
set "VENV_PY=%REPO_DIR%\.venv\Scripts\python.exe"

if not exist "%REPO_DIR%\civit_image_downloader.py" (
  echo GitHub downloader was not found in:
  echo %REPO_DIR%
  pause
  exit /b 1
)

if not exist "%VENV_PY%" (
  echo Creating Python virtual environment...
  py -3 -m venv "%REPO_DIR%\.venv"
  if errorlevel 1 (
    echo Python 3 could not create the environment. Install Python 3 and try again.
    pause
    exit /b 1
  )
)

if not exist "%REPO_DIR%\.deps-ready" (
  echo Installing downloader dependencies...
  "%VENV_PY%" -m pip install -r "%REPO_DIR%\requirements.txt"
  if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
  )
  echo ok>"%REPO_DIR%\.deps-ready"
)

if exist "%REPO_DIR%\.venv\Scripts\pythonw.exe" (
  start "" "%REPO_DIR%\.venv\Scripts\pythonw.exe" "%APP_DIR%civitai_gui.py"
) else (
  start "Civitai Gallery Downloader" "%VENV_PY%" "%APP_DIR%civitai_gui.py"
)
