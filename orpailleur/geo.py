"""Utilitaires geometriques : projection, entrees/sorties GeoJSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Sequence

from pyproj import Transformer
from shapely.geometry import LineString, mapping, shape
from shapely.ops import transform as shapely_transform

_TRANSFORMERS: dict[tuple[str, str], Transformer] = {}


def transformer(src: str, dst: str) -> Transformer:
    """Transformer pyproj mis en cache (leur construction est couteuse)."""
    key = (src, dst)
    if key not in _TRANSFORMERS:
        _TRANSFORMERS[key] = Transformer.from_crs(src, dst, always_xy=True)
    return _TRANSFORMERS[key]


def reproject(geom, src: str, dst: str):
    if src == dst:
        return geom
    return shapely_transform(transformer(src, dst).transform, geom)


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
