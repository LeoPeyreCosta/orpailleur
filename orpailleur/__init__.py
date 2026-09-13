"""Ciblage des troncons de cours d'eau propices aux depots d'or alluvionnaire."""

from __future__ import annotations

import subprocess
from pathlib import Path

__version__ = "0.1.0"

_RACINE = Path(__file__).resolve().parent.parent


def version_du_code() -> str:
    """Revision git du depot, pour estampiller les rapports.

    Deux rapports ont deja ete analyses en croyant qu'ils sortaient du dernier
    code alors qu'ils sortaient du precedent -- une fois parce que le fichier
    renvoye etait l'ancien, une fois parce que le depot n'avait pas ete mis a
    jour. Chaque aller-retour coute une dizaine de minutes de calcul et un
    diagnostic fonde sur de mauvais chiffres, ce qui est pire. Un rapport doit
    dire de quel code il sort.
    """
    try:
        sortie = subprocess.run(
            ["git", "-C", str(_RACINE), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False)
        revision = sortie.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "inconnue"
    if not revision:
        return "inconnue"

    modifie = subprocess.run(
        ["git", "-C", str(_RACINE), "status", "--porcelain", "--untracked-files=no"],
        capture_output=True, text=True, timeout=5, check=False)
    return revision + (" + modifications locales" if modifie.stdout.strip() else "")
