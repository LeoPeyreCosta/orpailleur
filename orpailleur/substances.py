"""Symboles de substances du BRGM, en clair.

La base livre « Au, Sb » la ou l'on souhaite lire « or, antimoine ». Le premier
symbole de la liste est la substance principale, les suivants sont accessoires.
La distinction compte : un gite dont l'or n'est qu'un sous-produit d'une
exploitation d'antimoine n'a pas la meme portee qu'un gite aurifere proprement
dit -- ni la meme teneur, ni le meme volume traite.
"""

from __future__ import annotations

import re

NOMS = {
    "Au": "or", "Ag": "argent", "Cu": "cuivre", "Pb": "plomb", "Zn": "zinc",
    "Sn": "etain", "W": "tungstene", "Sb": "antimoine", "As": "arsenic",
    "Fe": "fer", "Mn": "manganese", "Ni": "nickel", "Co": "cobalt",
    "Cr": "chrome", "Hg": "mercure", "Bi": "bismuth", "Mo": "molybdene",
    "U": "uranium", "Li": "lithium", "Be": "beryllium", "Nb": "niobium",
    "Ta": "tantale", "Ti": "titane", "Al": "aluminium", "Mg": "magnesium",
    "Sr": "strontium", "Ba": "barytine", "F": "fluorine", "S": "soufre",
    "P": "phosphates", "K": "potasse", "Na": "sel",
    "Py": "pyrite", "Gr": "graphite", "Kln": "kaolin", "Asb": "amiante",
    "Tc": "talc", "Gy": "gypse", "Qz": "quartz", "Fsp": "feldspath",
    "Diat": "diatomite", "Perl": "perlite", "Ca": "calcaire",
}


def nommer(symbole: str) -> str:
    """« Au » devient « or (Au) » ; un symbole inconnu est rendu tel quel."""
    symbole = symbole.strip()
    nom = NOMS.get(symbole) or NOMS.get(re.sub(r"\d+$", "", symbole))
    return f"{nom} ({symbole})" if nom else symbole


def lire(brut: str | None) -> dict | None:
    """Separe une liste de substances en principale et accessoires."""
    if not brut:
        return None
    symboles = [s.strip() for s in re.split(r"[,;/+]", str(brut)) if s.strip()]
    if not symboles:
        return None
    return {
        "principale": nommer(symboles[0]),
        "accessoires": [nommer(s) for s in symboles[1:]],
        "contient_or": "Au" in symboles,
        "or_principal": symboles[0] == "Au",
    }


def resume(brut: str | None) -> str:
    """Une ligne lisible : « or (Au), accessoirement antimoine (Sb) »."""
    lu = lire(brut)
    if not lu:
        return "substance non renseignee"
    if not lu["accessoires"]:
        return lu["principale"]
    return f"{lu['principale']}, accessoirement {', '.join(lu['accessoires'])}"
