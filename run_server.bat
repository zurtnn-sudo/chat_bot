@echo off
REM Start the English Tutor backend (offline, in-process llama.cpp model).
REM Serves on http://127.0.0.1:%PORT% for this machine only.
REM Port 8765 is taken on this PC by another app (WorkanaBidWatcher), so the
REM default here is 8770. Change PORT below if that one is also busy, and set the
REM SAME value as the client's "Server URL". For LAN serving see DEPLOY_OFFLINE.md.
setlocal
set "PORT=8770"
set "ROOT=%~dp0"
cd /d "%ROOT%backend"
if not exist ".venv\Scripts\python.exe" (
  echo Backend is not set up yet. Run setup_offline.bat first.
  pause
  exit /b 1
)
echo Starting English Tutor backend on http://127.0.0.1:%PORT%  (Ctrl+C to stop)
".venv\Scripts\python.exe" -m app.main --runtime llamacpp --port %PORT%
pause
