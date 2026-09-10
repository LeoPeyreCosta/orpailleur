#!/bin/bash
# Double-cliquez pour sonder les services et produire sonde.txt.
set -u
cd "$(dirname "$0")" || exit 1
echo ""
echo "  Sondage des services — comptez quelques minutes."
echo "  Le rapport sera ecrit dans sonde.txt, a cote de ce fichier."
echo ""
./orp sonder --sortie sonde.txt
echo ""
read -r -p "  Termine. Appuyez sur Entree pour fermer." _
