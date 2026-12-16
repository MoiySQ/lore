@echo off
setlocal
cd /d "%~dp0"
if not defined LORE_DATA_DIR if not defined STUDYMATE_DATA_DIR if exist "%~dp0data\local\" set "LORE_DATA_DIR=%~dp0data"
if not defined LORE_DATA_DIR if not defined STUDYMATE_DATA_DIR if exist "%~dp0..\..\StudyMate-app\studymate-desktop\data\local\" set "LORE_DATA_DIR=%~dp0..\..\StudyMate-app\studymate-desktop\data"
if exist "desktop\release\Lore\resources\lore-tauri.json" if exist "desktop\release\Lore\Lore.exe" (
    start "" "%~dp0desktop\release\Lore\Lore.exe"
    exit /b
)
node "%~dp0desktop\start.cjs"
if errorlevel 1 (
    echo Lore could not start. See the desktop README for build requirements.
    pause
    exit /b 1
)
