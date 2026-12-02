@echo off
cd /d "%~dp0"
if not defined PLUCKPLAY_GH if exist "%~dp0..\.release-work\bin\gh.exe" set "PLUCKPLAY_GH=%~dp0..\.release-work\bin\gh.exe"
if exist "%~dp0PluckPlay.exe" (
    start "" "%~dp0PluckPlay.exe" --admin
    exit /b 0
)
if exist "%~dp0..\.release-work\python-tools\PIL" set "PYTHONPATH=%~dp0..\.release-work\python-tools"
py -3 "%~dp0pluckplay.py" --admin
if errorlevel 1 pause
