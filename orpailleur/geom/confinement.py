"""Encaissement de la vallee, proxy de l'epaisseur des alluvions.

L'or se depose au contact du substratum. Ce qui rend un troncon exploitable
n'est donc pas seulement la qualite du piege, mais l'epaisseur de materiau
qui recouvre ce contact : trente centimetres de graviers sur bedrock se
travaillent, dix metres de remplissage non.

Cette epaisseur ne se mesure pas depuis un MNT, mais elle se devine par la
largeur du fond de vallee. Une vallee etroite, a versants proches, a peu de
place pour accumuler ; une large plaine alluviale a enfoui son substratum
sous des metres de fines. On echantillonne donc une section en travers de
part et d'autre du lit et l'on cherche a quelle distance le terrain se releve.

L'optimum n'est pas au plus etroit. Une gorge evacue tout et n'offre que des
marmites ; une plaine enfouit. Entre les deux, la vallee qui alterne
resserrements et petits elargissements est la configuration classique des
placiers exploitables.
"""

from __future__ import annotations

import math
from typing import Sequence

from shapely.geometry import LineString, Point

# Distances d'echantillonnage de part et d'autre du lit (m). Progression
# geometrique : la resolution utile est fine pres du lit, ou se joue le sort
# des petits cours d'eau, et grossiere au loin ou l'on ne cherche plus qu'a
# constater l'absence de versant.
DISTANCES = (10.0, 20.0, 40.0, 80.0, 160.0, 320.0)

# Rapport largeur de fond de vallee / largeur du lit le plus favorable.
RAPPORT_OPTIMAL = 8.0

# Note conservee par les gorges : peu de volume, mais des pieges rocheux reels.
PLANCHER_GORGE = 0.45


def direction_perpendiculaire(ligne: LineString, abscisse: float, ecart: float = 20.0):
    """Vecteur unitaire perpendiculaire a l'ecoulement, a cette abscisse."""
    avant = ligne.interpolate(max(0.0, abscisse - ecart))
    apres = ligne.interpolate(min(ligne.length, abscisse + ecart))
    dx, dy = apres.x - avant.x, apres.y - avant.y
    norme = math.hypot(dx, dy)
    if norme < 1e-6:
        return None
    return (-dy / norme, dx / norme)


def points_de_section(ligne: LineString, abscisse: float) -> list[Point]:
    """Points de la section en travers, rive gauche puis rive droite."""
    perp = direction_perpendiculaire(ligne, abscisse)
    if perp is None:
        return []
    centre = ligne.interpolate(abscisse)
    px, py = perp
    points = []
    for cote in (-1, 1):
        for distance in DISTANCES:
            points.append(Point(centre.x + px * distance * cote,
                                centre.y + py * distance * cote))
    return points


def seuil_versant(largeur_lit_m: float) -> float:
    """Hauteur au-dessus du lit qui marque la sortie du fond de vallee (m).

    Un seuil fixe n'a pas de sens : cinq metres au-dessus du lit sont
    negligeables dans la vallee de l'Herault et hors d'atteinte au bord d'un
    ruisseau, ou la terrasse commence a un metre. Le seuil suit donc la taille
    du cours d'eau, comme la hauteur de berge dont il derive.
    """
    return max(1.5, min(8.0, 1.5 + 0.08 * largeur_lit_m))


def demi_largeur_vallee(altitudes: Sequence[float | None], z_lit: float | None,
                        largeur_lit_m: float) -> float | None:
    """Distance a laquelle le terrain se releve au-dessus du fond de vallee.

    `altitudes` couvre une seule rive, dans l'ordre de DISTANCES.
    """
    if z_lit is None:
        return None
    seuil = seuil_versant(largeur_lit_m)
    for distance, z in zip(DISTANCES, altitudes):
        if z is not None and z - z_lit >= seuil:
            return distance
    # Le versant n'a pas ete atteint : le fond de vallee depasse notre portee.
    return None


def largeur_fond_de_vallee(altitudes_gauche, altitudes_droite, z_lit: float | None,
                           largeur_lit_m: float = 4.0) -> float | None:
    """Largeur du fond de vallee (m), ou None si elle excede la portee mesuree."""
    gauche = demi_largeur_vallee(altitudes_gauche, z_lit, largeur_lit_m)
    droite = demi_largeur_vallee(altitudes_droite, z_lit, largeur_lit_m)
    if gauche is None and droite is None:
        return None
    # Une rive atteinte suffit : on symetrise plutot que d'abandonner la mesure.
    if gauche is None:
        gauche = droite
    if droite is None:
        droite = gauche
    return gauche + droite


def score(largeur_vallee_m: float | None, largeur_lit_m: float) -> float:
    """Note [0,1] de l'encaissement, rapportee a la taille du cours d'eau.

    Trente metres de fond de vallee sont etroits pour l'Herault et larges pour
    un ruisseau : le rapport a la largeur du lit est la seule lecture qui vaille
    aux deux echelles.
    """
    if largeur_lit_m <= 0:
        return 0.0
    if largeur_vallee_m is None:
        # Versants jamais atteints a 320 m : plaine alluviale large, donc
        # remplissage epais. C'est une information, pas une absence de mesure.
        return 0.05

    rapport = largeur_vallee_m / largeur_lit_m
    cloche = math.exp(-((math.log(max(rapport, 1e-3) / RAPPORT_OPTIMAL)) ** 2) / 1.24)
    if rapport < RAPPORT_OPTIMAL:
        # Cote etroit, la note ne descend pas sous le plancher des gorges.
        return round(max(cloche, PLANCHER_GORGE), 4)
    return round(cloche, 4)
