"""Surfaces en eau de la BD TOPO : largeur reelle du lit.

Jusqu'ici la largeur venait de l'attribut `classe_de_largeur`, qui range les
cours d'eau en quatre paliers -- « entre 5 et 15 metres » vaut 10 m pour tout
le monde. Or la largeur intervient dans quatre criteres : elle fixe la fenetre
d'analyse de la courbure, le rapport rayon/largeur du critere de meandre, la
pente de regime, et le rapport d'encaissement. Une classe grossiere s'y propage
partout.

La couche des surfaces en eau donne le polygone du lit. En le recoupant par une
section perpendiculaire a l'ecoulement, on mesure la largeur au lieu de la
deviner. Les petits cours d'eau n'y figurent pas -- la BD TOPO ne les
represente qu'en ligne -- d'ou le repli sur la classe.
"""

from __future__ import annotations

import logging
from typing import Any

from shapely.geometry import LineString, shape
from shapely.strtree import STRtree

from ..geo import reproject
from . import wfs

log = logging.getLogger(__name__)

# Demi-longueur de la section de mesure. Au-dela, on risque de recouper un bras
# voisin ou un meandre adjacent plutot que le lit sous le troncon.
DEMI_SECTION_M = 120.0

# Natures a ne pas confondre avec un lit vif : l'eau y stagne, les fines
# recouvrent le fond et l'or s'y enfouit hors d'atteinte.
NATURES_STAGNANTES = ("retenue", "reservoir", "bassin", "plan d'eau", "lac", "etang", "étang")


class SurfacesEau:
    """Index des polygones de surface en eau."""

    def __init__(self, polygones: list, natures: list[str]):
        self.polygones = polygones
        self.natures = natures
        self._tree = STRtree(polygones) if polygones else None

    def __len__(self) -> int:
        return len(self.polygones)

    def mesurer(self, centre, perpendiculaire) -> tuple[float | None, str | None]:
        """Largeur du lit sous un point, et nature de la surface rencontree.

        Retourne (None, None) si aucun polygone ne couvre ce point : c'est le
        cas courant des petits cours d'eau, absents de cette couche.
        """
        if self._tree is None or perpendiculaire is None:
            return None, None

        px, py = perpendiculaire
        section = LineString([
            (centre.x - px * DEMI_SECTION_M, centre.y - py * DEMI_SECTION_M),
            (centre.x + px * DEMI_SECTION_M, centre.y + py * DEMI_SECTION_M),
        ])

        largeur, nature = 0.0, None
        for idx in self._tree.query(section):
            idx = int(idx)
            polygone = self.polygones[idx]
            # Seul le polygone qui porte reellement le troncon compte : un bras
            # voisin recoupe par la section gonflerait la mesure.
            if not polygone.contains(centre) and polygone.distance(centre) > 5.0:
                continue
            portion = section.intersection(polygone)
            if portion.is_empty:
                continue
            largeur += portion.length
            nature = nature or self.natures[idx]

        if largeur <= 0:
            return None, None
        return largeur, nature


def est_stagnante(nature: str | None) -> bool:
    return any(motif in (nature or "").lower() for motif in NATURES_STAGNANTES)


def fetch(cfg, bbox_wgs84, projected_crs: str) -> SurfacesEau:
    conf = cfg.section("sources.surfaces_eau")
    if not conf.get("url") or not conf.get("typename"):
        return SurfacesEau([], [])

    try:
        feats = wfs.fetch(
            url=conf["url"], typename=conf["typename"], bbox=bbox_wgs84,
            srs="EPSG:4326", version=conf.get("version", "2.0.0"),
            page_size=int(conf.get("page_size", 1000)),
            max_features=int(conf.get("max_features", 8000)))
    except Exception as exc:  # noqa: BLE001 - service tiers, repli prevu
        log.warning("Surfaces en eau indisponibles (%s) : largeur estimee par classe.",
                    str(exc)[:200])
        return SurfacesEau([], [])

    polygones, natures = [], []
    for feat in feats:
        if not feat.get("geometry"):
            continue
        try:
            geom = reproject(shape(feat["geometry"]), "EPSG:4326", projected_crs)
        except Exception:  # noqa: BLE001 - geometrie source douteuse
            continue
        if geom.is_empty:
            continue
        if not geom.is_valid:
            geom = geom.buffer(0)
        polygones.append(geom)
        natures.append(str((feat.get("properties") or {}).get("nature") or ""))

    log.info("Surfaces en eau : %d polygones.", len(polygones))
    return SurfacesEau(polygones, natures)
