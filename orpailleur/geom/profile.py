"""Profil en long : pente, ruptures de pente, puissance specifique.

C'est le critere physique central. Un cours d'eau transporte l'or tant qu'il en
a l'energie ; il le lache des que cette energie chute. Une rupture de pente --
passage d'un bief raide a un bief calme -- produit exactement cette chute, et
c'est la que se forment les concentrations. Le module compare donc
systematiquement l'energie du bief *amont* a celle du troncon courant.
"""

from __future__ import annotations

import logging
import math
from typing import Sequence

log = logging.getLogger(__name__)

# Exposant de la loi de Hack inversee : surface de bassin ~ longueur^(1/0.6).
HACK_EXPONENT = 1.0 / 0.6


def fill_gaps(values: Sequence[float | None]) -> list[float | None]:
    """Interpole lineairement les trous courts, laisse les longs a None."""
    out = list(values)
    n = len(out)
    i = 0
    while i < n:
        if out[i] is not None:
            i += 1
            continue
        start = i
        while i < n and out[i] is None:
            i += 1
        before = out[start - 1] if start > 0 else None
        after = out[i] if i < n else None
        if before is None or after is None:
            continue  # trou en bord de profil : non comblable
        span = i - start + 1
        for k in range(start, i):
            out[k] = before + (after - before) * (k - start + 1) / span
    return out


def smooth(values: Sequence[float | None], half_window: int = 2) -> list[float | None]:
    """Moyenne glissante : le RGE ALTI est bruite a l'echelle metrique."""
    out: list[float | None] = []
    n = len(values)
    for i in range(n):
        window = [v for v in values[max(0, i - half_window):min(n, i + half_window + 1)] if v is not None]
        out.append(sum(window) / len(window) if window else None)
    return out


def monotonic_downstream(values: Sequence[float | None]) -> list[float | None]:
    """Force la decroissance vers l'aval.

    Le MNT capture ponctuellement la vegetation ou un ouvrage d'art, ce qui cree
    des contre-pentes physiquement impossibles dans un lit vif. On rabote ces
    remontees, sans quoi les pentes calculees changent de signe n'importe ou.
    """
    out = list(values)
    running: float | None = None
    for i, v in enumerate(out):
        if v is None:
            continue
        if running is None or v <= running:
            running = v
        else:
            out[i] = running
    return out


class LongProfile:
    """Profil en long echantillonne d'un brin, et pentes derivees."""

    def __init__(self, distances: list[float], elevations: Sequence[float | None]):
        self.distances = distances
        raw = fill_gaps(elevations)
        self.elevations = monotonic_downstream(smooth(raw, half_window=2))
        self.coverage = sum(1 for z in elevations if z is not None) / max(1, len(elevations))

    def elevation_at(self, distance: float) -> float | None:
        if not self.distances:
            return None
        idx = min(range(len(self.distances)), key=lambda i: abs(self.distances[i] - distance))
        return self.elevations[idx]

    def slope(self, start_m: float, end_m: float) -> float | None:
        """Pente moyenne (m/m, positive vers l'aval) entre deux abscisses."""
        if end_m <= start_m:
            return None
        z1 = self.elevation_at(start_m)
        z2 = self.elevation_at(end_m)
        if z1 is None or z2 is None:
            return None
        return max(0.0, (z1 - z2) / (end_m - start_m))


# Denivele minimal du bief amont pour que la pente mesuree ait un sens. Le
# RGE ALTI est precis a quelques decimetres ; en deca, on lit du bruit.
DENIVELE_SIGNIFICATIF_M = 0.4


def slope_break_score(upstream_slope: float | None, local_slope: float | None,
                      upstream_window_m: float = 400.0) -> float:
    """Note [0,1] de la chute de pente entre le bief amont et le troncon.

    La note porte sur la chute *relative*, et rien d'autre. Une version
    anterieure ponderait par la pente amont absolue, ce qui revenait a exiger
    d'un fleuve la raideur d'un torrent : a chute relative egale, l'Herault
    marquait moitie moins qu'un de ses ruisseaux. Or c'est bien le rapport des
    pentes qui gouverne le depot, l'energie disponible etant portee par le
    critere de puissance specifique, qui tient compte du debit et de la largeur.

    Le seul garde-fou est metrologique : le bief amont doit descendre d'assez
    pour que sa pente soit mesurable, faute de quoi on note du bruit de MNT.
    Exprime en denivele et non en pente, ce seuil ne depend pas de la taille du
    cours d'eau.
    """
    if upstream_slope is None or local_slope is None:
        return 0.0
    if upstream_slope * upstream_window_m < DENIVELE_SIGNIFICATIF_M:
        return 0.0
    drop = (upstream_slope - local_slope) / upstream_slope
    return round(max(0.0, min(1.0, drop)), 4)


def specific_stream_power(slope: float | None, upstream_length_m: float, width_m: float) -> float | None:
    """Puissance specifique relative (unites arbitraires, comparables entre elles).

    omega = rho.g.Q.S / W, avec Q proportionnel a la surface drainee, elle-meme
    estimee par la loi de Hack a partir de la longueur du chevelu amont.
    """
    if slope is None or width_m <= 0:
        return None
    catchment = (max(upstream_length_m, 100.0) / 1000.0) ** HACK_EXPONENT
    return (catchment * slope) / width_m


def stream_power_drop_score(upstream_power: float | None, local_power: float | None) -> float:
    """Note [0,1] de la perte de puissance specifique vers l'aval."""
    if not upstream_power or not local_power or upstream_power <= 0:
        return 0.0
    drop = (upstream_power - local_power) / upstream_power
    return round(max(0.0, min(1.0, drop)), 4)


def pente_de_regime(width_m: float) -> float:
    """Pente d'equilibre attendue pour un lit de cette largeur (m/m).

    Un ruisseau de 2 m coule couramment a 3 %, un fleuve de 35 m a 0,2 % : juger
    les deux a la meme aune revient a declarer tout fleuve defavorable. La
    relation est ajustee sur ces ordres de grandeur usuels.
    """
    return 0.058 / max(width_m, 0.5) ** 0.95


def low_gradient_score(slope: float | None, width_m: float = 4.0) -> float:
    """Note [0,1] favorisant un bief plus plat que son propre regime.

    Ce qui depose n'est pas une pente faible dans l'absolu, mais une pente
    faible *pour ce cours d'eau la*. On compare donc la pente locale a celle
    qu'appelle sa largeur, et l'optimum se situe nettement en dessous : un bief
    en deca de son equilibre est un bief qui accumule.

    La note redescend aux pentes quasi nulles, ou le bief mort (retenue, plat
    marecageux) enfouit l'or sous des fines steriles.
    """
    if slope is None:
        return 0.0
    regime = pente_de_regime(width_m)
    if slope <= regime * 0.02:   # bief mort
        return 0.15
    rapport = slope / (regime * 0.4)   # optimum a 40 % de la pente de regime
    return round(math.exp(-((math.log(max(rapport, 1e-3))) ** 2) / 2.0), 4)
