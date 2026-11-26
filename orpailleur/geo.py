"""Utilitaires geometriques : projection, entrees/sorties GeoJSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import LineString, mapping, shape

_TRANSFORMERS: dict[tuple[str, str], Transformer] = {}


def transformer(src: str, dst: str) -> Transformer:
    """Transformer pyproj mis en cache (leur construction est couteuse)."""
    key = (src, dst)
    if key not in _TRANSFORMERS:
        _TRANSFORMERS[key] = Transformer.from_crs(src, dst, always_xy=True)
    return _TRANSFORMERS[key]


def force_2d(geom):
    """Supprime la composante Z d'une geometrie.

    La BD TOPO livre des troncons avec altitude, tandis que le nodage et le
    decoupage, qui reconstruisent des points, produisent du 2D. Un brin
    enchainant un troncon retaille et un troncon intact melange alors des
    coordonnees a deux et a trois valeurs, et shapely refuse de construire la
    ligne -- "inhomogeneous shape", au terme d'un traitement de plusieurs
    minutes.

    Le Z ne sert a rien ici : l'altitude vient du service altimetrique, jamais
    de la geometrie. On le retire des l'entree plutot que de le propager.
    """
    if geom is None or geom.is_empty or not geom.has_z:
        return geom
    return shapely.force_2d(geom)


def reproject(geom, src: str, dst: str):
    """Reprojette, et ramene systematiquement la geometrie en deux dimensions."""
    if src == dst:
        return force_2d(geom)
    tr = transformer(src, dst)
    # Transformation vectorisee : pyproj recoit toutes les coordonnees d'un
    # coup, au lieu d'un appel Python par sommet (shapely.ops.transform,
    # deprecie depuis shapely 2.1). include_z=False rend une geometrie 2D.
    return shapely.transform(
        geom, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])),
        include_z=False)


def bbox_to(bbox: Sequence[float], src: str, dst: str) -> tuple[float, float, float, float]:
    """Reprojette une bbox (minx, miny, maxx, maxy) en echantillonnant ses coins."""
    if src == dst:
        return tuple(bbox)  # type: ignore[return-value]
    tr = transformer(src, dst)
    xs, ys = [], []
    for x in (bbox[0], bbox[2]):
        for y in (bbox[1], bbox[3]):
            px, py = tr.transform(x, y)
            xs.append(px)
            ys.append(py)
    return (min(xs), min(ys), max(xs), max(ys))


def parse_bbox(text: str) -> tuple[float, float, float, float]:
    """Parse "minlon,minlat,maxlon,maxlat" en verifiant la coherence."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4:
        raise ValueError("La bbox doit compter 4 valeurs : minlon,minlat,maxlon,maxlat")
    minx, miny, maxx, maxy = (float(p) for p in parts)
    if minx >= maxx or miny >= maxy:
        raise ValueError("Bbox invalide : le coin min doit etre strictement inferieur au coin max.")
    return minx, miny, maxx, maxy


def iter_linestrings(geom) -> Iterable[LineString]:
    """Aplatit une geometrie en LineString simples (ignore le reste)."""
    if geom is None or geom.is_empty:
        return
    gtype = geom.geom_type
    if gtype == "LineString":
        yield geom
    elif gtype in ("MultiLineString", "GeometryCollection"):
        for part in geom.geoms:
            yield from iter_linestrings(part)


def load_geojson(path: str | Path) -> list[dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("type") == "FeatureCollection":
        return data.get("features", [])
    if data.get("type") == "Feature":
        return [data]
    raise ValueError(f"{path} n'est pas un GeoJSON Feature/FeatureCollection.")


def write_geojson(path: str | Path, features: list[dict[str, Any]], **extra: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"type": "FeatureCollection", "features": features}
    payload.update(extra)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    return path


def feature(geom, properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "geometry": mapping(geom), "properties": properties}


def geom_of(feat: dict[str, Any]):
    return shape(feat["geometry"])


def bbox_elargie(bbox_wgs84, marge_m: float, projected: str = "EPSG:2154"):
    """Dilate une emprise WGS84 d'une marge metrique, via un CRS projete."""
    if marge_m <= 0:
        return tuple(bbox_wgs84)
    minx, miny, maxx, maxy = bbox_to(bbox_wgs84, "EPSG:4326", projected)
    large = (minx - marge_m, miny - marge_m, maxx + marge_m, maxy + marge_m)
    return bbox_to(large, projected, "EPSG:4326")
