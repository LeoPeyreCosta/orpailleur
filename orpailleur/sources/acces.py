"""Routes et chemins de la BD TOPO : accessibilite des cibles.

L'accessibilite ne dit rien de la presence d'or et n'entre donc pas dans le
score : une bonne cible au fond d'un vallon reste une bonne cible. Elle decide
en revanche de l'usage qu'on en fait, et une sortie se prepare autrement selon
qu'une cible est au bord d'une departementale ou a deux heures de marche.
Elle est exportee comme attribut, jamais comme critere.
"""

from __future__ import annotations

import logging

from shapely.geometry import shape
from shapely.strtree import STRtree

from ..geo import reproject
from . import wfs

log = logging.getLogger(__name__)


class ReseauRoutier:
    def __init__(self, geometries: list, libelles: list[str]):
        self.geometries = geometries
        self.libelles = libelles
        self._tree = STRtree(geometries) if geometries else None

    def __len__(self) -> int:
        return len(self.geometries)

    def plus_proche(self, geom) -> tuple[float | None, str | None]:
        """(distance en m, libelle) de l'acces le plus proche."""
        if self._tree is None:
            return None, None
        idx = self._tree.nearest(geom)
        if idx is None:
            return None, None
        idx = int(idx)
        return round(float(geom.distance(self.geometries[idx]))), self.libelles[idx]


def _libelle(props: dict) -> str:
    """Designation lisible d'un troncon routier."""
    nom = (props.get("cpx_numero") or props.get("nom_collaboratif_gauche")
           or props.get("cpx_toponyme_route_nommee") or "")
    nature = props.get("nature") or "voie"
    return f"{nature} {nom}".strip()[:80]


def fetch(cfg, bbox_wgs84, projected_crs: str) -> ReseauRoutier:
    conf = cfg.section("sources.acces")
    if not conf.get("url") or not conf.get("typename"):
        return ReseauRoutier([], [])

    try:
        feats = wfs.fetch(
            url=conf["url"], typename=conf["typename"], bbox=bbox_wgs84,
            srs="EPSG:4326", version=conf.get("version", "2.0.0"),
            page_size=int(conf.get("page_size", 1000)),
            max_features=int(conf.get("max_features", 12000)))
    except Exception as exc:  # noqa: BLE001 - service tiers, attribut optionnel
        log.warning("Reseau routier indisponible (%s) : accessibilite non renseignee.",
                    str(exc)[:200])
        return ReseauRoutier([], [])

    # Les voies interdites au public ne sont pas un acces.
    exclues = {str(n).lower() for n in conf.get("natures_exclues", [])}

    geometries, libelles = [], []
    for feat in feats:
        if not feat.get("geometry"):
            continue
        props = feat.get("properties") or {}
        if str(props.get("nature", "")).lower() in exclues:
            continue
        try:
            geom = reproject(shape(feat["geometry"]), "EPSG:4326", projected_crs)
        except Exception:  # noqa: BLE001
            continue
        if geom.is_empty:
            continue
        geometries.append(geom)
        libelles.append(_libelle(props))

    log.info("Reseau routier : %d troncons d'acces.", len(geometries))
    return ReseauRoutier(geometries, libelles)
