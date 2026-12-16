@echo off
setlocal
cd /d "%~dp0"
if exist "desktop\release\StudyMate\resources\lore-tauri.json" if exist "desktop\release\StudyMate\StudyMate.exe" (
    if not defined STUDYMATE_DATA_DIR if exist "%~dp0data\local\" set "STUDYMATE_DATA_DIR=%~dp0data"
    start "" "%~dp0desktop\release\StudyMate\StudyMate.exe"
    exit /b
)
node "%~dp0desktop\start.cjs"
if errorlevel 1 (
    echo Lore could not start. See the desktop README for build requirements.
    pause
    exit /b 1
)
