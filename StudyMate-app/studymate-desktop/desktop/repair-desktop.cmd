@echo off
setlocal
set "package=%~dp0release\StudyMate"
if not exist "%package%\resources\lore-tauri.json" (
    echo The Lore portable package is missing. Build it with npm run pack.
    pause
    exit /b 1
)
call "%~dp0..\start-desktop.cmd"
exit /b %errorlevel%
