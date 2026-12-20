@echo off
setlocal EnableDelayedExpansion
cd /d %~dp0
title Live Meteor Shower Tracker

rem --- 0) One-time: offer a desktop shortcut ---
set "LMST_MARKER=%APPDATA%\LiveMeteorShowerTracker\shortcut_prompted.txt"
if not exist "%LMST_MARKER%" (
  set /p ADDSHORTCUT="Create a 'Live Meteor Shower Tracker' shortcut on your Desktop? [Y/n] "
  if /i not "!ADDSHORTCUT!"=="n" (
    powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Live Meteor Shower Tracker.lnk'); $sc.TargetPath = '%~dp0run.bat'; $sc.WorkingDirectory = '%~dp0'; $sc.Save()"
    echo Shortcut created on your Desktop.
  )
  mkdir "%APPDATA%\LiveMeteorShowerTracker" 2>nul
  echo done> "%LMST_MARKER%"
)

rem --- 0.5) Ensure the detection engine (vendor submodule) is present ---
rem MetLib lives in the vendored MetDetPy git submodule; ZIP downloads and plain
rem clones without --recurse-submodules leave it empty (worker then fails with
rem "No module named 'metlib'").
if not exist "vendor\MetDetPy\MetLib" (
  echo [setup] Detection engine missing. Downloading it with git...
  where git >nul 2>nul
  if errorlevel 1 (
    echo [error] git is not installed, so the detection engine cannot be downloaded.
    echo         Install git from https://git-scm.com and run this file again, or re-clone with:
    echo         git clone --recurse-submodules https://github.com/R03LV1S/live-meteor-shower-tracker.git
    echo         Note: ZIP downloads from GitHub do NOT include the engine.
    pause
    exit /b 1
  )
  git submodule update --init --recursive
  if not exist "vendor\MetDetPy\MetLib" (
    echo [error] Could not download the detection engine. Check your internet connection,
    echo         then run: git submodule update --init --recursive
    pause
    exit /b 1
  )
)

rem --- 1) Ensure uv is installed (official installer, non-interactive) ---
where uv >nul 2>nul
if errorlevel 1 (
  echo [setup] uv not found. Installing uv...
  powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
  set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
  where uv >nul 2>nul
  if errorlevel 1 (
    echo [error] uv installation failed. See https://docs.astral.sh/uv/ and try again.
    pause
    exit /b 1
  )
)

rem --- 2) Ensure FFmpeg is available (best effort, non-interactive) ---
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo [setup] FFmpeg not found. Trying winget...
  where winget >nul 2>nul
  if not errorlevel 1 (
    winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements --silent
    set "PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%PATH%"
  )
  where ffmpeg >nul 2>nul
  if errorlevel 1 (
    echo [warning] FFmpeg still not found. Some sources may fail to load.
    echo           Install later from https://ffmpeg.org/download.html or run: winget install Gyan.FFmpeg
  )
)

rem --- 3) Adaptive pipeline: detect hardware, install deps, start server, open browser ---
rem A dragged file (or path) as first arg becomes the pre-filled source.
set "LMST_EXTRA=%*"
if not "%~1"=="" set "LMST_EXTRA=--source %~1"
uv run python -m meteortrack.bootstrap --serve --port 8765 %LMST_EXTRA%
if errorlevel 1 (
  echo.
  echo [error] The tracker stopped with an error. Please screenshot this window for help.
  pause
)
endlocal