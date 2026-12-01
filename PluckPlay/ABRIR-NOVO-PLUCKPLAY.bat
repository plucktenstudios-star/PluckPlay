@echo off
setlocal
cd /d "%~dp0desktop"
if not exist "node_modules\electron\dist\electron.exe" (
    echo Execute npm ci na pasta desktop para instalar o Electron.
    pause
    exit /b 1
)
if not exist "dist\index.html" (
    call npm run build
    if errorlevel 1 (
        pause
        exit /b 1
    )
)
if /i "%~1"=="demo" (
    start "" "%CD%\node_modules\electron\dist\electron.exe" "%CD%"
) else (
    start "" "%CD%\node_modules\electron\dist\electron.exe" "%CD%" --catalogo-real
)
