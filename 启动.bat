@echo off
cd /d "%~dp0"
title Freddeazy - Video Downloader

echo ========================================================
echo          Freddeazy Video Downloader Starting...
echo ========================================================
echo.
echo Local Web UI: http://127.0.0.1:8000
echo Opening browser automatically...
echo Notice: Please keep this command window open while using.
echo.

python run.py

if errorlevel 1 (
    echo.
    echo [ERROR] Server failed to start.
    pause
)
