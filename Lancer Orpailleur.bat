@echo off
REM Double-cliquez ce fichier pour demarrer Orpailleur sous Windows.
REM Au premier lancement il installe ce qu'il faut, ce qui prend une a deux minutes.

setlocal
cd /d "%~dp0"
if "%PORT%"=="" set PORT=8080

echo.
echo   Orpailleur - ciblage des troncons propices aux depots d'or
echo   ------------------------------------------------------------
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo   Python est introuvable.
  echo   Installez-le depuis https://www.python.org/downloads/
  echo   en cochant "Add Python to PATH", puis relancez.
  goto :fin
)

if not exist ".venv\Scripts\python.exe" (
  echo   Creation de l'environnement Python ^(premier lancement^)...
  python -m venv .venv
  if errorlevel 1 goto :erreur_venv
)

.venv\Scripts\python.exe -c "import shapely, pyproj, yaml, requests" >nul 2>&1
if errorlevel 1 (
  echo   Installation des dependances Python ^(une a deux minutes^)...
  .venv\Scripts\python.exe -m pip install --quiet --upgrade pip >nul 2>&1
  .venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
  if errorlevel 1 goto :erreur_pip
  echo   Dependances Python installees.
)

where node >nul 2>&1
if errorlevel 1 (
  echo   Node.js est introuvable.
  echo   Installez-le depuis https://nodejs.org/ puis relancez.
  goto :fin
)

if not exist "node_modules\express" (
  echo   Installation des dependances Node...
  call npm install --silent --no-audit --no-fund
  if errorlevel 1 goto :erreur_npm
  echo   Dependances Node installees.
)

REM Sans jeu de donnees la carte s'ouvrirait vide.
if not exist "front\data\demo.geojson" (
  echo   Preparation du jeu de demonstration...
  .venv\Scripts\python.exe tests\demo_synthetique.py >nul 2>&1
)

echo.
echo   Demarrage du serveur sur http://localhost:%PORT%
echo   Laissez cette fenetre ouverte tant que vous utilisez la carte.
echo   Pour arreter : Ctrl-C, ou fermez cette fenetre.
echo.

start "" "http://localhost:%PORT%"
node server\server.js
goto :fin

:erreur_venv
echo   Creation de l'environnement Python impossible.
goto :fin
:erreur_pip
echo   Installation des dependances Python impossible.
goto :fin
:erreur_npm
echo   npm install a echoue.
goto :fin

:fin
echo.
pause
endlocal
