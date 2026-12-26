@echo off
REM HDU daily digest - web server launcher (double-click to run)
REM ASCII only + CRLF on purpose (Chinese text lives in web/README.md).
cd /d "%~dp0.."
where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found in PATH. Install Python 3.11+ first.
  pause
  exit /b 1
)
python web\server.py --port 8088
echo.
echo [server stopped] press any key to close.
pause >nul
