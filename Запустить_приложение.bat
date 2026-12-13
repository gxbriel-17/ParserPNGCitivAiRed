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
  py -3.12 -m venv "%REPO_DIR%\.venv"
  if errorlevel 1 (
    echo Python 3.12 could not create the environment. Install Python 3.12 and try again.
    pause
    exit /b 1
  )
)

"%VENV_PY%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)"
if errorlevel 1 (
  echo The existing virtual environment does not use Python 3.12.
  echo Remove CivitAI_Image_grabber_upstream\.venv and run this launcher again.
  pause
  exit /b 1
)

set "LOCK_FILE=%REPO_DIR%\requirements.lock.txt"
set "REQ_HASH="
for /f "skip=1 delims=" %%H in ('certutil -hashfile "%LOCK_FILE%" SHA256 ^| findstr /v "CertUtil"') do (
  if not defined REQ_HASH set "REQ_HASH=%%H"
)
set "CUR_HASH="
if exist "%REPO_DIR%\.deps-ready" (
  set /p CUR_HASH=<"%REPO_DIR%\.deps-ready"
)

if not "%REQ_HASH%"=="%CUR_HASH%" (
  echo Installing downloader dependencies...
  "%VENV_PY%" -m pip install -r "%LOCK_FILE%"
  if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
  )
  >"%REPO_DIR%\.deps-ready" echo %REQ_HASH%
)

if exist "%REPO_DIR%\.venv\Scripts\pythonw.exe" (
  start "" "%REPO_DIR%\.venv\Scripts\pythonw.exe" "%APP_DIR%civitai_gui.py"
) else (
  start "Civitai Gallery Downloader" "%VENV_PY%" "%APP_DIR%civitai_gui.py"
)
