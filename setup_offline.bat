@echo off
REM ===========================================================================
REM  English Tutor - OFFLINE backend setup for Windows (no internet required).
REM  Run this once on the target machine after copying the CHAT_BOT folder.
REM  It installs Python 3.10 (if missing), creates backend\.venv, and installs
REM  every backend package from the bundled wheels in dependency_programe\wheels.
REM ===========================================================================
setlocal
set "ROOT=%~dp0"
set "DEP=%ROOT%dependency_programe"
set "WHEELS=%DEP%\wheels"
set "BACKEND=%ROOT%backend"

echo.
echo ============================================================
echo   English Tutor - OFFLINE backend setup
echo ============================================================
echo.

REM --- 1. Locate Python 3.10 -------------------------------------------------
set "PYCMD="
py -3.10 --version >nul 2>&1 && set "PYCMD=py -3.10"
if not defined PYCMD (
  python -c "import sys;sys.exit(0 if sys.version_info[:2]==(3,10) else 1)" >nul 2>&1 && set "PYCMD=python"
)
if not defined PYCMD (
  echo Python 3.10 was not found.
  echo Launching the bundled installer - IMPORTANT: tick "Add python.exe to PATH".
  echo.
  "%DEP%\python\python-3.10.11-amd64.exe"
  echo.
  echo When the installer finishes, CLOSE this window and run setup_offline.bat
  echo again so the updated PATH is picked up.
  pause
  exit /b 0
)
echo Using Python: %PYCMD%

REM --- 2. Create / validate the virtual environment -------------------------
REM A venv copied from another PC or user account hard-codes the path of the
REM Python that built it; that path does not exist here, so the copied .venv is
REM dead. Test it and rebuild from scratch if it cannot run.
set "VENV=%BACKEND%\.venv"
set "VPY=%VENV%\Scripts\python.exe"
if exist "%VPY%" (
  "%VPY%" -c "import sys" >nul 2>&1
  if errorlevel 1 (
    echo Existing backend\.venv was built on another machine - rebuilding it...
    rmdir /s /q "%VENV%"
  ) else (
    echo Reusing existing backend\.venv
  )
)
if not exist "%VPY%" (
  echo Creating virtual environment at backend\.venv ...
  %PYCMD% -m venv "%VENV%"
)
if not exist "%VPY%" ( echo Failed to create the virtual environment. & pause & exit /b 1 )

REM --- 3. Install all backend packages OFFLINE ------------------------------
echo Installing backend packages from bundled wheels (no internet) ...
"%VPY%" -m pip install --no-index --find-links "%WHEELS%" -r "%BACKEND%\requirements.txt" --disable-pip-version-check
if errorlevel 1 ( echo. & echo *** Dependency install FAILED. *** & pause & exit /b 1 )

echo.
echo ============================================================
echo   Backend is ready.  Start the tutor server with:
echo.
echo       run_server.bat
echo.
echo   (The desktop client lives in the electron folder - see
echo    DEPLOY_OFFLINE.md for the one-time Node + client steps.)
echo ============================================================
pause
