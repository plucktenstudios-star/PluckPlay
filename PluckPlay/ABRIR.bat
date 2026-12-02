@echo off
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
  py -3 "%~dp0pluckplay.py"
  if not errorlevel 1 exit /b 0
  pause
  exit /b 1
)
where python >nul 2>&1
if not errorlevel 1 (
  python "%~dp0pluckplay.py"
  if not errorlevel 1 exit /b 0
  pause
  exit /b 1
)
echo Python 3 nao encontrado. Instale pelo site https://www.python.org/downloads/windows/
echo Marque Add Python to PATH durante a instalacao.
pause
