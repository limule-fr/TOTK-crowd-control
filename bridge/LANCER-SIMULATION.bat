@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=."

where python >nul 2>nul
if not errorlevel 1 (
    python -m totk_cc --simulate --demo
    goto end
)

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m totk_cc --simulate --demo
    goto end
)

echo.
echo ERREUR : Python 3 est introuvable.
echo Installe Python 3.11 ou plus recent depuis :
echo https://www.python.org/downloads/windows/
echo Pendant l'installation, coche "Add python.exe to PATH".
echo Puis ferme et relance cette fenetre.
echo.
pause
exit /b 1

:end
if errorlevel 1 (
    echo.
    echo Le lancement a echoue. Verifie le message d'erreur ci-dessus.
)
echo.
pause
