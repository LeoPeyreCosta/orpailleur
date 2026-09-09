#!/bin/bash
#
# Double-cliquez ce fichier pour demarrer Orpailleur.
#
# Au premier lancement il installe ce qu'il faut (environnement Python et
# dependances Node), ce qui prend une ou deux minutes. Les fois suivantes il
# demarre directement.

set -u

# Un double-clic depuis le Finder demarre dans le dossier personnel : on se
# replace dans le dossier du projet, qui est celui de ce script.
cd "$(dirname "$0")" || { echo "Dossier du projet introuvable."; exit 1; }

PORT="${PORT:-8080}"
VENV=".venv"
ROUGE=$'\033[31m'; VERT=$'\033[32m'; JAUNE=$'\033[33m'; GRAS=$'\033[1m'; FIN=$'\033[0m'

echo ""
echo "${GRAS}  Orpailleur${FIN} — ciblage des troncons propices aux depots d'or"
echo "  ------------------------------------------------------------"
echo ""

echec() {
  echo ""
  echo "${ROUGE}  $1${FIN}"
  echo ""
  echo "  Fermez cette fenetre apres avoir lu le message."
  read -r -p "  Appuyez sur Entree pour quitter." _
  exit 1
}

# --------------------------------------------------------------- Python ----

PYTHON=""
for candidat in python3.12 python3.11 python3.10 python3 python; do
  if command -v "$candidat" >/dev/null 2>&1; then
    version=$("$candidat" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) || continue
    majeure=${version%%.*}; mineure=${version##*.}
    if [ "$majeure" -ge 3 ] && [ "$mineure" -ge 9 ]; then PYTHON="$candidat"; break; fi
  fi
done
[ -n "$PYTHON" ] || echec "Python 3.9 ou plus recent est introuvable.
  Installez-le depuis https://www.python.org/downloads/ puis relancez."

if [ ! -x "$VENV/bin/python" ]; then
  echo "  Creation de l'environnement Python (premier lancement)..."
  "$PYTHON" -m venv "$VENV" || echec "Creation de l'environnement Python impossible."
fi

# Les dependances sont-elles en place ? On teste l'import plutot que de
# relancer pip a chaque demarrage.
if ! "$VENV/bin/python" -c "import shapely, pyproj, yaml, requests" >/dev/null 2>&1; then
  echo "  Installation des dependances Python (une a deux minutes)..."
  "$VENV/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1
  "$VENV/bin/python" -m pip install --quiet -r requirements.txt \
    || echec "Installation des dependances Python impossible."
  echo "  ${VERT}Dependances Python installees.${FIN}"
fi

# ----------------------------------------------------------------- Node ----

command -v node >/dev/null 2>&1 || echec "Node.js est introuvable.
  Installez-le depuis https://nodejs.org/ puis relancez."

if [ ! -d "node_modules/express" ]; then
  echo "  Installation des dependances Node..."
  npm install --silent --no-audit --no-fund || echec "npm install a echoue.
  Si le message parle de permissions, lancez dans un Terminal :
      sudo chown -R \$(whoami) ~/.npm"
  echo "  ${VERT}Dependances Node installees.${FIN}"
fi

# ------------------------------------------------------------- Donnees ----

# Sans aucun jeu de donnees, la carte s'ouvrirait vide : on fabrique la
# demonstration hors ligne pour qu'il y ait toujours quelque chose a voir.
if ! ls front/data/*.geojson >/dev/null 2>&1; then
  echo "  Preparation du jeu de demonstration..."
  "$VENV/bin/python" tests/demo_synthetique.py >/dev/null 2>&1 \
    || echo "  ${JAUNE}Jeu de demonstration indisponible (sans consequence).${FIN}"
fi

# ------------------------------------------------------------- Serveur ----

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echec "Le port $PORT est deja utilise.
  Une autre instance d'Orpailleur tourne peut-etre deja :
  ouvrez http://localhost:$PORT dans votre navigateur.
  Sinon, relancez avec un autre port :  PORT=8090 ./'Lancer Orpailleur.command'"
fi

echo ""
echo "  Demarrage du serveur sur ${GRAS}http://localhost:$PORT${FIN}"
echo "  ${JAUNE}Laissez cette fenetre ouverte tant que vous utilisez la carte.${FIN}"
echo "  Pour arreter : Ctrl-C, ou fermez simplement cette fenetre."
echo ""

PORT="$PORT" node server/server.js &
SERVEUR=$!

# Arreter le serveur quand la fenetre se ferme ou sur Ctrl-C.
trap 'echo ""; echo "  Arret du serveur."; kill "$SERVEUR" 2>/dev/null; exit 0' INT TERM HUP

# Laisser le serveur se lier au port avant d'ouvrir le navigateur.
sleep 2
if kill -0 "$SERVEUR" 2>/dev/null; then
  if command -v open >/dev/null 2>&1; then open "http://localhost:$PORT"        # macOS
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "http://localhost:$PORT" # Linux
  fi
fi

wait "$SERVEUR"
