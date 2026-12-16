@echo off
cd /d "%~dp0"
setlocal
set "ELECTRON_RUN_AS_NODE="
set "STUDYMATE_ORIGIN="
if exist "desktop\release\StudyMate\StudyMate.exe" (
    icacls "%~dp0desktop\release\StudyMate" /grant "*S-1-15-2-1:(OI)(CI)(RX)" "*S-1-15-2-2:(OI)(CI)(RX)" >nul 2>&1
    if errorlevel 1 (
        echo Windows could not grant read access to the StudyMate program directory.
        echo Run this launcher from your normal Windows account.
        pause
        exit /b 1
    )
    if not defined STUDYMATE_DATA_DIR if exist "%~dp0data\local\" set "STUDYMATE_DATA_DIR=%~dp0data"
    start "" "%~dp0desktop\release\StudyMate\StudyMate.exe"
    exit /b
)
if exist "desktop\node_modules\electron\dist\electron.exe" (
    icacls "%~dp0desktop\node_modules\electron\dist" /grant "*S-1-15-2-1:(OI)(CI)(RX)" "*S-1-15-2-2:(OI)(CI)(RX)" >nul 2>&1
    if errorlevel 1 (
        echo Windows could not grant read access to Electron.
        pause
        exit /b 1
    )
    start "" "%~dp0desktop\node_modules\electron\dist\electron.exe" "%~dp0desktop"
    exit /b
)
echo StudyMate Desktop is missing. Build it from the desktop directory.
pause
exit /b 1
