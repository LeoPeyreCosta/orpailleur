"""Morphometrie du trace : sinuosite, courbure, rive interne, largeur.

C'est ici qu'est traduit le critere de terrain le plus classique : dans un
virage, l'eau ralentit a l'intrados et la force centrifuge repousse les
materiaux legers vers l'exterieur. L'or, dense, coupe au plus court et se
depose sur la rive interne. Le module dit donc non seulement "ce troncon est
en courbe" mais "voici de quel cote marcher".
"""

from __future__ import annotations

import math
from typing import Any

from shapely.geometry import LineString, Point

# Rapport rayon de courbure / largeur pour lequel le banc de convexite est le
# mieux developpe. Valeur classique de la litterature fluviale.
OPTIMAL_R_OVER_W = 2.5

# La longueur d'onde d'un meandre vaut environ 12 fois la largeur du lit. La
# fenetre d'analyse de la courbure doit suivre cette echelle : une fenetre fixe
# lisserait plusieurs virages sur un ruisseau et n'en verrait aucun sur un
# grand cours d'eau.
MEANDER_WAVELENGTH_RATIO = 12.0
MIN_CURVATURE_WINDOW_M = 60.0
MAX_CURVATURE_WINDOW_M = 1200.0


def _point_at(line: LineString, distance: float) -> Point:
    return line.interpolate(max(0.0, min(distance, line.length)))


def sinuosity(chain_geom: LineString, mid_m: float, window_m: float) -> float:
    """Longueur curviligne / distance a vol d'oiseau sur une fenetre centree."""
    half = window_m / 2.0
    start = max(0.0, mid_m - half)
    end = min(chain_geom.length, mid_m + half)
    curvilinear = end - start
    if curvilinear <= 1.0:
        return 1.0
    straight = _point_at(chain_geom, start).distance(_point_at(chain_geom, end))
    if straight <= 0.1:
        return 1.0
    return max(1.0, curvilinear / straight)


def curvature(chain_geom: LineString, mid_m: float, window_m: float) -> tuple[float, int]:
    """Retourne (rayon de courbure en m, sens du virage).

    Le sens vaut +1 pour un virage a gauche dans le sens de l'ecoulement
    (l'intrados est alors en rive gauche), -1 a droite, 0 si le trace est droit.
    Le rayon est calcule par le cercle circonscrit aux trois points de la fenetre.
    """
    half = window_m / 2.0
    p1 = _point_at(chain_geom, max(0.0, mid_m - half))
    p2 = _point_at(chain_geom, mid_m)
    p3 = _point_at(chain_geom, min(chain_geom.length, mid_m + half))

    v1 = (p2.x - p1.x, p2.y - p1.y)
    v2 = (p3.x - p2.x, p3.y - p2.y)
    cross = v1[0] * v2[1] - v1[1] * v2[0]

    a = p2.distance(p3)
    b = p1.distance(p3)
    c = p1.distance(p2)
    area = abs(cross) / 2.0

    if area < 1e-6 or a * b * c == 0:
        return math.inf, 0
    radius = (a * b * c) / (4.0 * area)
    return radius, (1 if cross > 0 else -1)


def inner_bank_label(turn: int) -> str:
    return {1: "rive gauche", -1: "rive droite"}.get(turn, "indetermine")


def estimate_width(props: dict[str, Any], upstream_length_m: float) -> float:
    """Largeur du lit (m) : attribut BD TOPO si present, sinon relation empirique.

    A defaut de mesure, on passe par la geometrie hydraulique : la largeur croit
    comme la racine du debit, lui-meme croissant avec le bassin draine. Le
    chevelu amont sert de proxy de ce bassin.
    """
    declared = props.get("largeur_m")
    if declared:
        try:
            value = float(declared)
            if value > 0:
                return value
        except (TypeError, ValueError):
            pass
    km = max(upstream_length_m, 100.0) / 1000.0
    return max(0.8, min(80.0, 1.6 * math.sqrt(km)))


def moving_average(values: list[float | None], half_window: int) -> list[float | None]:
    """Moyenne glissante ignorant les trous."""
    out: list[float | None] = []
    n = len(values)
    for i in range(n):
        lo, hi = max(0, i - half_window), min(n, i + half_window + 1)
        window = [v for v in values[lo:hi] if v is not None]
        out.append(sum(window) / len(window) if window else None)
    return out


def curvature_window(width_m: float) -> float:
    """Fenetre d'analyse de la courbure, calee sur la longueur d'onde attendue."""
    return max(MIN_CURVATURE_WINDOW_M,
               min(MAX_CURVATURE_WINDOW_M, MEANDER_WAVELENGTH_RATIO * width_m))


def meander_score(radius: float, width: float, sinuos: float) -> float:
    """Note [0,1] de la propension du troncon a porter un banc de convexite.

    La sinuosite porte le signal principal : elle est robuste, calculable meme
    sur une geometrie moyennement precise. Le rapport rayon/largeur ne fait que
    moduler, dans une plage bornee : un virage trop serre creuse au lieu de
    deposer, un virage trop lache ne piege rien, mais aucun des deux ne doit
    annuler un trace franchement sinueux si la geometrie source est grossiere.
    """
    if width <= 0:
        return 0.0

    # La sinuosite sature vers 1.6 : au-dela le gain de piegeage est marginal.
    sinu = min(1.0, max(0.0, (sinuos - 1.05) / 0.55))
    if sinu <= 0.0:
        return 0.0

    if math.isfinite(radius):
        ratio = radius / width
        bell = math.exp(-((math.log(max(ratio, 1e-3) / OPTIMAL_R_OVER_W)) ** 2) / 0.72)
    else:
        bell = 0.0  # trace rectiligne
    return round(sinu * (0.45 + 0.55 * bell), 4)
