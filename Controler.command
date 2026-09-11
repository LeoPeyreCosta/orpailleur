#!/bin/bash
# Double-cliquez pour analyser les quatre zones de reference et produire
# controle.txt, le rapport comparatif a renvoyer.
set -u
cd "$(dirname "$0")" || exit 1
echo ""
echo "  Controle du modele sur quatre zones dont la teneur en or est connue."
echo "  Comptez une dizaine de minutes par zone."
echo ""
echo "  Pour une version plus rapide et moins fine, lancez plutot dans un"
echo "  terminal :   ./orp controler --rapide"
echo ""
./orp controler --sortie controle.txt --dossier front/data/controle
echo ""
read -r -p "  Termine. Appuyez sur Entree pour fermer." _
