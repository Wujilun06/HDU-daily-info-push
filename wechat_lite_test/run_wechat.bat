@echo off
setlocal

cd /d "%~dp0"

set "PY="
if exist "C:\Users\WJL\AppData\Local\Programs\Python\Python311\python.exe" (
    set "PY=C:\Users\WJL\AppData\Local\Programs\Python\Python311\python.exe"
)
if "%PY%"=="" (
    where py >nul 2>nul && set "PY=py"
)
if "%PY%"=="" (
    where python >nul 2>nul && set "PY=python"
)
if "%PY%"=="" (
    echo [ERROR] Python not found. Install Python 3.11 or edit PY inside this script.
    pause
    exit /b 1
)

if not exist "run.py" (
    echo [ERROR] run.py not found in this folder.
    pause
    exit /b 1
)

echo ============================================================
echo  WeChat Lite Scraper - one-click launcher
echo  (Double-click to run. See README.md for cookie setup.)
echo ============================================================
echo.

"%PY%" run.py
set "RC=%errorlevel%"

echo.
if not "%RC%"=="0" (
    echo [ERROR] Scraper exited with code %RC%.
    echo Maybe cookies are not configured yet - see README.md.
    echo Window stays open: press any key to close.
    pause
    exit /b %RC%
)

echo [OK] Done.
if /i "%~1"=="/keep" (
    echo (window kept open via /keep)
    pause
) else (
    ping -n 4 127.0.0.1 >nul
)
endlocal
