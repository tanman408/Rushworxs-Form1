@echo off
rem Double-click to open the Rushworxs Form 1 Helper in your browser (the window version). Leave this black window open.
setlocal
cd /d "%~dp0"
set "READY="
if exist .venv\Scripts\python.exe .venv\Scripts\python.exe -c "import yaml, fitz, playwright" >nul 2>&1 && set "READY=1"
if not defined READY (
  echo First time on this computer: setting up the helper. This takes a few minutes.
  echo.
  call install.cmd
)
.venv\Scripts\python.exe -c "import yaml, fitz, playwright" >nul 2>&1 || (
  echo.
  echo Setup didn't finish: see the messages above.
  pause
  exit /b 1
)
title Rushworxs Form 1 Helper - leave this window open
.venv\Scripts\python.exe src\gui.py & exit /b
