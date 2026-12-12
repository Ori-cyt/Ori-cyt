@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo [ERROR] Python not found.
  echo Install Python 3.8+ from https://www.python.org/downloads/
  echo IMPORTANT: check "Add python.exe to PATH" during setup.
  echo.
  pause
  exit /b 1
)

echo Checking dependencies: requests, mutagen ...
python -m pip install --quiet --disable-pip-version-check requests mutagen
if errorlevel 1 (
  echo.
  echo [ERROR] pip install failed. Check your network or proxy.
  echo.
  pause
  exit /b 1
)

echo.
if "%~1"=="" (
  echo Filling covers and lyrics for the library folder set in MusicVault ...
  python music_getter.py --fill auto
) else (
  echo Filling covers and lyrics for: %~1
  python music_getter.py --fill "%~1"
)

echo.
echo Done. Re-open MusicVault to see the new covers and lyrics.
echo.
pause
