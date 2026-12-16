@echo off
setlocal
cd /d "%~dp0"
if not defined LORE_DATA_DIR if not defined STUDYMATE_DATA_DIR if exist "%~dp0data\local\" set "LORE_DATA_DIR=%~dp0data"
if not defined LORE_DATA_DIR if not defined STUDYMATE_DATA_DIR if exist "%~dp0..\..\StudyMate-app\studymate-desktop\data\local\" set "LORE_DATA_DIR=%~dp0..\..\StudyMate-app\studymate-desktop\data"
if defined LOCALAPPDATA if not defined CARGO_HOME if exist "%LOCALAPPDATA%\LoreBuild\cargo-home\registry\" set "CARGO_HOME=%LOCALAPPDATA%\LoreBuild\cargo-home"
if defined LOCALAPPDATA if not defined CARGO_TARGET_DIR if exist "%LOCALAPPDATA%\LoreBuild\cargo\release\" set "CARGO_TARGET_DIR=%LOCALAPPDATA%\LoreBuild\cargo"
node "%~dp0desktop\start.cjs"
if errorlevel 1 (
    echo Lore could not start. See the desktop README for build requirements.
    pause
    exit /b 1
)
