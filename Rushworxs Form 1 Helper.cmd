@echo off
rem Double-click to open the Rushworxs Form 1 Helper in your browser (the window version). Leave this black window open.
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo First time on this computer: setting up the helper. This takes a few minutes.
  echo.
  call install.cmd
)
if not exist .venv\Scripts\python.exe (
  echo.
  echo Setup didn't finish: see the messages above.
  pause
  exit /b 1
)
title Rushworxs Form 1 Helper - leave this window open
.venv\Scripts\python.exe src\gui.py & exit /b
