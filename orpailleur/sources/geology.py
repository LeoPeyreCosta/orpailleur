"""Geologie BRGM : formations et accidents tectoniques.

Le score geologique ne cherche pas "de l'or sur la carte" : il cherche les
encaissants qui hebergent les filons aurifers du socle francais (quartz,
cisaillements, series metamorphiques) et le materiau de placer qui les recoit.
"""

from __future__ import annotations

import logging
from typing import Any

from shapely.geometry import shape
from shapely.strtree import STRtree

from ..geo import reproject
from . import wfs

log = logging.getLogger(__name__)


class GeologyLayer:
    """Index spatial des formations, avec classification lithologique."""

    def __init__(self, polygons: list, labels: list[str], classes: list[str]):
        self.polygons = polygons
        self.labels = labels
        self.classes = classes
        self._tree = STRtree(polygons) if polygons else None

    def __len__(self) -> int:
        return len(self.polygons)

    def at(self, geom) -> list[tuple[str, str]]:
        """Retourne les (classe, libelle) des formations intersectant geom."""
        if self._tree is None:
            return []
        hits = []
        for idx in self._tree.query(geom):
            idx = int(idx)
            if self.polygons[idx].intersects(geom):
                hits.append((self.classes[idx], self.labels[idx]))
        return hits

    def parts(self, secteur) -> dict[str, float]:
        """Part de surface occupee par chaque classe lithologique dans `secteur`.

        Retenir la meilleure classe presente donnerait pleine confiance a un
        petit pointement granitique isole au milieu d'un bassin sedimentaire.
        Ce qui compte, quand on lit une carte au millionieme pour deviner un
        bassin qu'on n'a pas acquis, c'est ce qui le couvre majoritairement.
        """
        if self._tree is None or secteur.is_empty:
            return {}
        total = secteur.area
        if total <= 0:
            return {}
        aires: dict[str, float] = {}
        for idx in self._tree.query(secteur):
            idx = int(idx)
            part = self.polygons[idx].intersection(secteur)
            if part.is_empty:
                continue
            aires[self.classes[idx]] = aires.get(self.classes[idx], 0.0) + part.area
        return {classe: aire / total for classe, aire in aires.items()}

    def distance_favorable(self, secteur, reference) -> float:
        """Distance de `reference` au socle favorable le plus proche du secteur.

        Une lithologie n'est pas une source ponctuelle dont il faudrait mesurer
        l'eloignement : des lors qu'elle affleure quelque part en amont, le
        ruisseau qui en descend rejoint le reseau connu a cette distance-la, et
        non a celle du centre de gravite du secteur.
        """
        if self._tree is None or secteur.is_empty:
            return 0.0
        distances = [
            self.polygons[int(idx)].intersection(secteur).distance(reference)
            for idx in self._tree.query(secteur)
            if self.classes[int(idx)] in ("source_forte", "source_moderee")
            and not self.polygons[int(idx)].intersection(secteur).is_empty
        ]
        return float(min(distances)) if distances else 0.0


class FaultLayer:
    def __init__(self, lines: list):
        self.lines = lines
        self._tree = STRtree(lines) if lines else None

    def __len__(self) -> int:
        return len(self.lines)

    def distance(self, geom) -> float | None:
        """Distance (m) a l'accident le plus proche, None si aucune donnee."""
        if self._tree is None:
            return None
        idx = self._tree.nearest(geom)
        if idx is None:
            return None
        return float(geom.distance(self.lines[int(idx)]))


def classify(description: str, litho_cfg: dict) -> str:
    """Range une description BRGM dans une classe lithologique."""
    text = (description or "").lower()
    if not text:
        return "inconnu"

    primary = litho_cfg.get("primary_source", {})
    if any(kw in text for kw in primary.get("strong", [])):
        return "source_forte"
    if any(kw in text for kw in litho_cfg.get("placer_host", [])):
        return "placer"
    if any(kw in text for kw in primary.get("moderate", [])):
        return "source_moderee"
    # Rattrapage par la famille lithologique, que la couche publie dans un
    # champ a part. Un encaissant dont le nom de roche n'est pas dans la liste
    # ci-dessus reste reconnu comme socle.
    if any(f in text for f in litho_cfg.get("familles_socle", [])):
        return "source_moderee"
    if any(kw in text for kw in litho_cfg.get("unfavourable", [])):
        return "defavorable"
    return "neutre"


def _description(props: dict[str, Any], fields: list[str]) -> str:
    """Concatene les champs descriptifs disponibles (les schemas BRGM varient)."""
    parts = []
    for field in fields:
        for key in (field, field.lower(), field.upper()):
            value = props.get(key)
            if value:
                parts.append(str(value))
                break
    if not parts:  # dernier recours : tout champ textuel un peu long
        parts = [str(v) for v in props.values() if isinstance(v, str) and len(v) > 8]
    return " | ".join(parts)


def fetch_formations(cfg, bbox_wgs84, projected_crs: str) -> GeologyLayer:
    conf = cfg.section("sources.geology")
    litho = cfg.section("lithology")
    typename, feats = wfs.fetch_first_available(
        url=conf["url"],
        typenames=conf.get("formation_typenames", []),
        bbox=bbox_wgs84,
        srs="EPSG:4326",
        version=conf.get("version", "1.1.0"),
        page_size=1000,
        max_features=8000,
    )
    if not feats:
        log.warning("Aucune formation geologique recuperee : le score geologique sera neutre.")
        return GeologyLayer([], [], [])

    log.info("Geologie : couche %s (%d formations)", typename, len(feats))
    fields = conf.get("description_fields", [])
    polygons, labels, classes = [], [], []
    for feat in feats:
        if not feat.get("geometry"):
            continue
        try:
            geom = reproject(shape(feat["geometry"]), "EPSG:4326", projected_crs)
        except Exception:
            continue
        if geom.is_empty:
            continue
        if not geom.is_valid:
            geom = geom.buffer(0)
        desc = _description(feat.get("properties") or {}, fields)
        polygons.append(geom)
        labels.append(desc[:180])
        classes.append(classify(desc, litho))
    return GeologyLayer(polygons, labels, classes)


def fetch_faults(cfg, bbox_wgs84, projected_crs: str) -> FaultLayer:
    conf = cfg.section("sources.geology")
    typename, feats = wfs.fetch_first_available(
        url=conf["url"],
        typenames=conf.get("fault_typenames", []),
        bbox=bbox_wgs84,
        srs="EPSG:4326",
        version=conf.get("version", "1.1.0"),
        page_size=1000,
        max_features=5000,
    )
    lines = []
    for feat in feats:
        if not feat.get("geometry"):
            continue
        try:
            lines.append(reproject(shape(feat["geometry"]), "EPSG:4326", projected_crs))
        except Exception:
            continue
    if lines:
        log.info("Accidents tectoniques : couche %s (%d objets)", typename, len(lines))
    return FaultLayer(lines)
