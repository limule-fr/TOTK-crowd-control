@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if not errorlevel 1 (
    set "PY=python"
    goto build
)
where py >nul 2>nul
if not errorlevel 1 (
    set "PY=py -3"
    goto build
)
echo Python 3 est requis. Installe-le depuis https://www.python.org/downloads/windows/
pause
exit /b 1

:build
%PY% -m pip install --upgrade pyinstaller
if errorlevel 1 goto error
%PY% -m PyInstaller --noconfirm --clean --onedir --console ^
  --name TOTK-Crowd-Control ^
  --paths bridge ^
  --add-data "shared;shared" ^
  --add-data "bridge/dashboard;bridge/dashboard" ^
  launcher_entry.py
if errorlevel 1 goto error
copy /Y "bridge\config.json" "dist\TOTK-Crowd-Control\config.json" >nul
echo.
echo Executable cree dans dist\TOTK-Crowd-Control\TOTK-Crowd-Control.exe
pause
exit /b 0

:error
echo.
echo La compilation a echoue.
pause
exit /b 1
