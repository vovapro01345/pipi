@echo off
REM Сборка PIPI в EXE (Windows)
setlocal

echo [1/5] Installing dependencies...
py -3.12 -m pip install -r requirements-dev.txt || goto :err

echo [2/5] Downloading yt-dlp.exe...
if not exist yt-dlp.exe (
    powershell -Command "Invoke-WebRequest https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe -OutFile yt-dlp.exe"
)

echo [3/5] Running PyInstaller...
py -3.12 -m PyInstaller PIPI.spec --clean --noconfirm || goto :err

echo [4/5] Copying yt-dlp.exe next to pipi.exe...
copy /Y yt-dlp.exe dist\pipi.exe.folder\yt-dlp.exe 2>nul
if not exist dist\pipi.exe.folder mkdir dist\pipi.exe.folder
copy /Y yt-dlp.exe dist\yt-dlp.exe

echo [5/5] Done.
echo.
echo Build output: dist\pipi.exe
echo Put yt-dlp.exe next to pipi.exe if not bundled.
exit /b 0

:err
echo BUILD FAILED
exit /b 1