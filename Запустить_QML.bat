@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "APP_DIR=%~dp0"
set "REPO_DIR=%APP_DIR%CivitAI_Image_grabber_upstream"
set "VENV_DIR=%REPO_DIR%\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "QML_LOCK=%APP_DIR%requirements-qml.lock.txt"
set "DOWNLOADER_LOCK=%REPO_DIR%\requirements.lock.txt"
set "DEPS_MARKER=%VENV_DIR%\.qml-deps-ready"

if not exist "%APP_DIR%app_qml.py" goto missing_file
if not exist "%REPO_DIR%\civit_image_downloader.py" goto missing_file
if not exist "%QML_LOCK%" goto missing_file
if not exist "%DOWNLOADER_LOCK%" goto missing_file
if not exist "%APP_DIR%tools\qml_dependency_hash.py" goto missing_file

if exist "%VENV_PY%" goto check_python
echo Creating Python 3.12 virtual environment...
py -3.12 -m venv "%VENV_DIR%"
if errorlevel 1 goto create_failed

:check_python
"%VENV_PY%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)"
if errorlevel 1 goto wrong_python

set "REQ_HASH="
for /f "delims=" %%H in ('call "%VENV_PY%" "%APP_DIR%tools\qml_dependency_hash.py"') do set "REQ_HASH=%%H"
if not defined REQ_HASH goto hash_failed
set "CUR_HASH="
if exist "%DEPS_MARKER%" set /p CUR_HASH=<"%DEPS_MARKER%"
if not "%REQ_HASH%"=="%CUR_HASH%" goto install_deps
"%VENV_PY%" -c "import PySide6.QtQuick, PySide6.QtQml, PySide6.QtQuickControls2, httpx, aiofiles, PIL, tqdm, tenacity"
if errorlevel 1 goto install_deps
goto launch

:install_deps
echo Installing or updating QML and downloader dependencies...
"%VENV_PY%" -m pip install -r "%QML_LOCK%"
if errorlevel 1 goto install_failed
"%VENV_PY%" -c "import PySide6.QtQuick, PySide6.QtQml, PySide6.QtQuickControls2, httpx, aiofiles, PIL, tqdm, tenacity"
if errorlevel 1 goto install_failed
>"%DEPS_MARKER%" echo %REQ_HASH%

:launch
if /i "%~1"=="--check" goto check_ok
if exist "%VENV_DIR%\Scripts\pythonw.exe" goto launch_windowed
"%VENV_PY%" "%APP_DIR%app_qml.py"
if errorlevel 1 goto launch_failed
exit /b 0

:check_ok
echo QML environment is ready.
exit /b 0

:launch_windowed
start "" "%VENV_DIR%\Scripts\pythonw.exe" "%APP_DIR%app_qml.py"
if errorlevel 1 goto launch_failed
exit /b 0

:missing_file
echo [ERROR] Application or dependency lock file is missing.
goto failed
:create_failed
echo [ERROR] Install Python 3.12 with the Python launcher, then retry.
goto failed
:wrong_python
echo [ERROR] The existing virtual environment must use Python 3.12.
echo Rename the folder "%VENV_DIR%" and run this launcher again.
goto failed
:hash_failed
echo [ERROR] Could not calculate dependency file hashes.
goto failed
:install_failed
echo [ERROR] Dependency installation failed. Check your internet connection and retry.
goto failed
:launch_failed
echo [ERROR] Application launch failed. Run app_qml.py with python.exe for details.
:failed
pause
exit /b 1
