"""Bassins versants topographiques de la BD TOPO.

Sert a une seule chose, mais elle est decisive : savoir de quel terrain
descend un cours d'eau qui entre dans la fenetre deja forme.

Le reseau hydrographique coute trop cher pour etre acquis sur des dizaines de
kilometres. Une tete de reseau posee sur le bord de l'emprise acquise n'est
donc pas une source, mais une coupure -- le point ou un bassin qu'on n'a pas
regarde se deverse dans le reseau connu. Le Salat entre dans n'importe quelle
fenetre en drainant deja des centaines de kilometres carres de socle pyreneen.

La version precedente devinait ce bassin dans un demi-disque ouvert vers
l'amont. C'etait un pis-aller assume : le demi-disque deborde sur les bassins
voisins et en manque des morceaux. Le polygone de bassin versant donne
l'emprise reelle, sur le meme service et au meme format que le reste.

Le sondage a montre que la couche ne porte aucun champ de surface. Ce n'est pas
genant : on a la geometrie, donc l'aire se calcule. Il a montre aussi que ces
bassins sont a l'echelle de la zone hydrographique BD Carthage -- quatre
polygones sur une emprise de travail. Trop grossier pour donner un bassin par
troncon, exactement la bonne echelle pour une tete de reseau coupee.
"""

from __future__ import annotations

import logging

from shapely.geometry import shape
from shapely.strtree import STRtree

from ..geo import reproject
from . import wfs

log = logging.getLogger(__name__)


class BassinsLayer:
    """Index spatial des bassins versants topographiques."""

    def __init__(self, polygones: list, toponymes: list[str]):
        self.polygones = polygones
        self.toponymes = toponymes
        self._tree = STRtree(polygones) if polygones else None

    def __len__(self) -> int:
        return len(self.polygones)

    def contenant(self, point):
        """(polygone, toponyme) du bassin qui contient ce point, sinon (None, "").

        Un point pose exactement sur une ligne de partage peut n'appartenir a
        aucun polygone au sens strict ; on se rabat alors sur le plus proche,
        ce qui revient au meme a quelques metres pres.
        """
        if self._tree is None:
            return None, ""
        candidats = [int(i) for i in self._tree.query(point)]
        for idx in candidats:
            if self.polygones[idx].contains(point):
                return self.polygones[idx], self.toponymes[idx]
        idx = self._tree.nearest(point)
        if idx is None:
            return None, ""
        idx = int(idx)
        if self.polygones[idx].distance(point) > 50.0:
            return None, ""
        return self.polygones[idx], self.toponymes[idx]


def fetch(cfg, bbox_wgs84, projected_crs: str) -> BassinsLayer:
    conf = cfg.section("sources.bassins_versants")
    if not conf.get("url") or not conf.get("typename") or not conf.get("actif", True):
        return BassinsLayer([], [])

    try:
        feats = wfs.fetch(
            url=conf["url"], typename=conf["typename"], bbox=bbox_wgs84,
            srs="EPSG:4326", version=conf.get("version", "2.0.0"),
            page_size=int(conf.get("page_size", 500)),
            max_features=int(conf.get("max_features", 2000)))
    except Exception as exc:  # noqa: BLE001 - service tiers, repli prevu
        log.warning("Bassins versants indisponibles (%s) : l'amont regional sera "
                    "devine dans un demi-disque.", str(exc)[:200])
        return BassinsLayer([], [])

    polygones, toponymes = [], []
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
        props = feat.get("properties") or {}
        polygones.append(geom)
        toponymes.append(str(props.get("toponyme")
                             or props.get("libelle_du_bassin_hydrographique") or ""))

    if polygones:
        aires = sorted(p.area / 1e6 for p in polygones)
        log.info("Bassins versants : %d polygone(s), de %.0f a %.0f km2.",
                 len(polygones), aires[0], aires[-1])
    return BassinsLayer(polygones, toponymes)
