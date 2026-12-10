@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=bridge"

where python >nul 2>nul
if not errorlevel 1 (
    python -m totk_cc --config bridge\config.json --target yuzu %*
    goto end
)

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m totk_cc --config bridge\config.json --target yuzu %*
    goto end
)

echo.
echo ERREUR : Python 3 est introuvable.
echo Installe Python 3.11 ou plus recent depuis :
echo https://www.python.org/downloads/windows/
echo Coche "Add python.exe to PATH" pendant l'installation.
echo.
pause
exit /b 1

:end
if errorlevel 1 echo Le programme s'est arrete avec une erreur.
pause
