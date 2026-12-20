@echo off
title AI Signal Desk Launcher
echo Starting AI Signal Desk (Backend :8088 + Frontend :5173)...

set "PY_BIN=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PY_BIN%" set "PY_BIN=python"

start "AI-Signal-Backend" cmd /k "cd /d "%~dp0backend" && "%PY_BIN%" -m uvicorn app.main:app --host 127.0.0.1 --port 8088 --reload"
start "AI-Signal-Frontend" cmd /k "cd /d "%~dp0frontend" && npm run dev"

echo.
echo Open http://127.0.0.1:5173 in your browser!
pause
