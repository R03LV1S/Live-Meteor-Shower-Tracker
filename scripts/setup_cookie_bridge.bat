@echo off
setlocal
set "EXT_DIR=%~dp0..\companion_extension"
for %%I in ("%EXT_DIR%") do set "EXT_DIR=%%~fI"

if not exist "%EXT_DIR%\manifest.json" (
  echo [ERROR] companion_extension not found at "%EXT_DIR%"
  pause
  exit /b 1
)

echo %EXT_DIR%| clip
echo Copied extension folder path to clipboard:
echo   %EXT_DIR%
echo.
echo 1. Enable "Developer mode" (top-right) in your browser Extensions page.
echo 2. Click "Load unpacked" and paste the path (Ctrl+V), or drag the folder onto the page.
echo 3. Pin "Meteor Tracker Cookie Bridge" to your toolbar.

start "" explorer.exe "%EXT_DIR%"
start "" "brave://extensions"
endlocal
