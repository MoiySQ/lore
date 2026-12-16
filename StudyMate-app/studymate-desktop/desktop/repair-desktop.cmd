@echo off
setlocal
set "package=%~dp0release\StudyMate"
if not exist "%package%\StudyMate.exe" (
    echo StudyMate.exe is missing from the portable release directory.
    pause
    exit /b 1
)
call "%~dp0..\start-desktop.cmd"
exit /b %errorlevel%
