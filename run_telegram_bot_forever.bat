@echo off
setlocal

cd /d "%~dp0"
title Telegram Download Bot

set "BOT_SCRIPT=pov.py"
set "BOT_ARGS=--telegram-bot"
set "RESTART_DELAY=5"
set "VENV_PYTHON=%~dp0.venv\Scripts\python.exe"
set "PYTHON_BIN="
set "LOG_FILE=%~dp0telegram_bot_runner.log"

if exist "%VENV_PYTHON%" (
    set "PYTHON_BIN=%VENV_PYTHON%"
) else (
    set "PYTHON_BIN=python"
)

if /I "%PYTHON_BIN%"=="python" (
    where python >nul 2>nul
)

if errorlevel 1 (
    echo [%date% %time%] Python was not found. Install Python or create .venv first.
    >> "%LOG_FILE%" echo [%date% %time%] Python was not found. Install Python or create .venv first.
    pause
    exit /b 1
)

if not exist "%BOT_SCRIPT%" (
    echo [%date% %time%] Bot script not found: %BOT_SCRIPT%
    >> "%LOG_FILE%" echo [%date% %time%] Bot script not found: %BOT_SCRIPT%
    pause
    exit /b 1
)

:restart
echo [%date% %time%] Starting Telegram bot with "%PYTHON_BIN%"...
>> "%LOG_FILE%" echo [%date% %time%] Starting Telegram bot with "%PYTHON_BIN%"...
"%PYTHON_BIN%" "%BOT_SCRIPT%" %BOT_ARGS% >> "%LOG_FILE%" 2>&1
set "EXIT_CODE=%ERRORLEVEL%"

echo [%date% %time%] Bot stopped with exit code %EXIT_CODE%.
>> "%LOG_FILE%" echo [%date% %time%] Bot stopped with exit code %EXIT_CODE%.
echo [%date% %time%] Restarting in %RESTART_DELAY% seconds...
>> "%LOG_FILE%" echo [%date% %time%] Restarting in %RESTART_DELAY% seconds...
timeout /t %RESTART_DELAY% /nobreak >nul
goto restart
