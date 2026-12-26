@echo off
setlocal
cd /d "%~dp0"
title BI Agent
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% --version >nul 2>nul || (
  echo Python was not found. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during the installation.
  pause & exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Preparing the app. This happens only once and takes a few minutes...
  %PY% -m venv .venv || (echo The environment could not be created. & pause & exit /b 1)
)
if not exist ".venv\installed.txt" (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || (
    echo The installation failed. Check your internet connection and start this file again.
    pause & exit /b 1
  )
  echo ok> ".venv\installed.txt"
)
echo.
echo The app opens in your browser. Keep this window open while you use it.
echo Close this window to stop the app.
echo.
".venv\Scripts\python.exe" -m streamlit run app.py
pause
