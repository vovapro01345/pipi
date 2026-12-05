
@echo off
setlocal EnableExtensions
title PIPI - Build

:: ============================================================
:: PIPI Build Script
:: Python 3.12 + Virtual Environment + PyInstaller
:: ============================================================

cd /d "%~dp0"
if errorlevel 1 (
    echo [ERROR] Cannot access project directory.
    exit /b 1
)

set "VENV_DIR=%~dp0.venv"
set "PYTHON=%VENV_DIR%\Scripts\python.exe"
set "SPEC_FILE=%~dp0PIPI.spec"
set "DIST_DIR=%~dp0dist"
set "BUILD_DIR=%~dp0build"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

echo.
echo ============================================================
echo                     PIPI BUILD
echo ============================================================
echo.

:: [1/7] Check Python launcher
echo [1/7] Checking Python 3.12...

where py >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python launcher 'py' was not found.
    goto :error
)

py -3.12 --version
if errorlevel 1 (
    echo [ERROR] Python 3.12 is not installed or unavailable.
    goto :error
)

:: [2/7] Check project files
echo.
echo [2/7] Checking project files...

if not exist "%SPEC_FILE%" (
    echo [ERROR] PIPI.spec not found.
    goto :error
)

if not exist "requirements-dev.txt" (
    echo [ERROR] requirements-dev.txt not found.
    goto :error
)

:: [3/7] Create or validate virtual environment
echo.
echo [3/7] Preparing Python environment...

if exist "%PYTHON%" (
    "%PYTHON%" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)" >nul 2>&1
    if errorlevel 1 (
        echo [INFO] Recreating incompatible virtual environment...
        rmdir /s /q "%VENV_DIR%"
        if errorlevel 1 goto :error
    )
)

if not exist "%PYTHON%" (
    echo [INFO] Creating Python 3.12 virtual environment...
    py -3.12 -m venv "%VENV_DIR%"
    if errorlevel 1 goto :error
)

"%PYTHON%" -c "import sys; print('Using Python:', sys.version.split()[0]); raise SystemExit(0 if sys.version_info[:2] == (3, 12) else 1)"
if errorlevel 1 (
    echo [ERROR] Virtual environment is not using Python 3.12.
    goto :error
)

:: [4/7] Install dependencies
echo.
echo [4/7] Installing dependencies...

"%PYTHON%" -m pip install --upgrade pip
if errorlevel 1 goto :error

if exist "requirements.txt" (
    echo [INFO] Installing application requirements...
    "%PYTHON%" -m pip install -r requirements.txt
    if errorlevel 1 goto :error
)

echo [INFO] Installing development requirements...
"%PYTHON%" -m pip install -r requirements-dev.txt
if errorlevel 1 goto :error

:: [5/7] Clean previous build
echo.
echo [5/7] Cleaning previous build...

if exist "%BUILD_DIR%" (
    rmdir /s /q "%BUILD_DIR%"
    if errorlevel 1 goto :error
)

if exist "%DIST_DIR%" (
    rmdir /s /q "%DIST_DIR%"
    if errorlevel 1 goto :error
)

:: [6/7] Build executable
echo.
echo [6/7] Building PIPI.exe with PyInstaller...

"%PYTHON%" -m PyInstaller --clean --noconfirm "%SPEC_FILE%"
if errorlevel 1 goto :error

if not exist "%DIST_DIR%\pipi.exe" (
    echo [ERROR] Executable was not generated.
    goto :error
)

:: [7/7] Copy external plugins and configuration
echo.
echo [7/7] Preparing distribution files...

if exist "plugins\" (
    echo [INFO] Copying plugins...

    robocopy "plugins" "%DIST_DIR%\plugins" /E /R:2 /W:1 /XD "__pycache__" /XF "*.pyc" "*.pyo"

    :: Robocopy codes below 8 are successful.
    if errorlevel 8 (
        echo [ERROR] Failed to copy plugins.
        goto :error
    )
) else (
    echo [WARNING] Plugins directory not found.
)

if exist "config.example.json" (
    copy /Y "config.example.json" "%DIST_DIR%\config.example.json" >nul
    if errorlevel 1 goto :error
)

:: Final check
if not exist "%DIST_DIR%\pipi.exe" (
    echo [ERROR] Final executable is missing.
    goto :error
)

echo.
echo ============================================================
echo                  BUILD COMPLETED!
echo ============================================================
echo.
echo Executable: %DIST_DIR%\pipi.exe
echo Plugins:    %DIST_DIR%\plugins
echo Config:     %DIST_DIR%\config.example.json
echo.
exit /b 0

:error
echo.
echo ============================================================
echo                     BUILD FAILED
echo ============================================================
echo.
echo Check the error messages above.
echo.
exit /b 1
