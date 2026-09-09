"""Acquisition du reseau hydrographique.

Source primaire : BD TOPO (IGN) via la Geoplateforme, la plus fine et la mieux
attribuee pour la France metropolitaine. Repli : OpenStreetMap via Overpass,
qui couvre le monde entier mais sans largeur ni regime fiables.
"""

from __future__ import annotations

import logging
from typing import Any

import requests
from shapely.geometry import shape

from ..geo import bbox_to, iter_linestrings
from . import wfs

log = logging.getLogger(__name__)

# Valeurs de l'attribut BD TOPO "position_par_rapport_au_sol" a rejeter :
# un troncon souterrain ne se prospecte pas.
_UNDERGROUND = {"-1", "-2", "-3"}


def fetch_network(cfg, bbox_wgs84: tuple[float, float, float, float]) -> list[dict[str, Any]]:
    """Retourne les troncons hydrographiques bruts en WGS84."""
    conf = cfg.section("sources.hydrography")
    try:
        features = _fetch_bdtopo(conf, bbox_wgs84)
        if features:
            return features
        log.warning("BD TOPO n'a rien retourne sur l'emprise, repli sur OpenStreetMap.")
    except (wfs.WFSError, requests.RequestException) as exc:
        log.warning("BD TOPO indisponible (%s), repli sur OpenStreetMap.", exc)
    return _fetch_osm(conf.get("fallback", {}), bbox_wgs84)


def _fetch_bdtopo(conf: dict, bbox: tuple[float, float, float, float]) -> list[dict[str, Any]]:
    raw = wfs.fetch(
        url=conf["url"],
        typename=conf["typename"],
        bbox=bbox,
        srs="EPSG:4326",
        version=conf.get("version", "2.0.0"),
        page_size=int(conf.get("page_size", 1000)),
        max_features=int(conf.get("max_features", 20000)),
    )
    return [f for f in (_normalise_bdtopo(x, conf) for x in raw) if f]


def _normalise_bdtopo(feat: dict[str, Any], conf: dict) -> dict[str, Any] | None:
    props = feat.get("properties") or {}

    if conf.get("exclude_fictif", True) and str(props.get("fictif", "")).lower() in ("true", "oui", "1"):
        return None
    if str(props.get("position_par_rapport_au_sol", "0")) in _UNDERGROUND:
        return None
    if conf.get("keep_only_natural", True):
        nature = str(props.get("nature", "") or "").lower()
        if any(bad in nature for bad in ("canal", "aqueduc", "conduit", "buse")):
            return None

    geom = feat.get("geometry")
    if not geom:
        return None

    return {
        "geometry": geom,
        "properties": {
            "source": "BDTOPO",
            "id": props.get("cleabs") or props.get("id"),
            "nom": props.get("cpx_toponyme_de_cours_d_eau") or props.get("nom_cours_d_eau") or None,
            "largeur_m": _parse_width(props),
            "regime": props.get("persistance") or props.get("regime"),
            "strahler": _parse_int(props.get("strahler") or props.get("numero_d_ordre")),
        },
    }


def _parse_width(props: dict) -> float | None:
    """La largeur BD TOPO est tantot numerique, tantot une classe textuelle."""
    value = props.get("largeur") or props.get("largeur_moyenne")
    if value in (None, ""):
        return None
    try:
        width = float(value)
        return width if width > 0 else None
    except (TypeError, ValueError):
        pass
    classes = {
        "entre 0 et 5 m": 2.5,
        "entre 5 et 15 m": 10.0,
        "entre 15 et 50 m": 32.5,
        "plus de 50 m": 60.0,
    }
    return classes.get(str(value).strip().lower())


def _parse_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _fetch_osm(conf: dict, bbox: tuple[float, float, float, float]) -> list[dict[str, Any]]:
    """Repli OpenStreetMap via Overpass (bbox Overpass = sud,ouest,nord,est)."""
    if not conf:
        return []
    minx, miny, maxx, maxy = bbox
    kinds = "|".join(conf.get("waterways", ["river", "stream"]))
    query = f"""
    [out:json][timeout:120];
    way["waterway"~"^({kinds})$"]({miny},{minx},{maxy},{maxx});
    out geom;
    """
    try:
        response = requests.post(
            conf["url"], data={"data": query}, timeout=180,
            headers={"User-Agent": wfs.USER_AGENT},
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        # Overpass est frequemment sature (504). C'est un repli, pas la source
        # principale : on renvoie vide plutot que de faire echouer l'analyse
        # sur une trace brute.
        log.warning("Repli OpenStreetMap indisponible (%s).", exc)
        return []

    features = []
    for element in response.json().get("elements", []):
        coords = [[p["lon"], p["lat"]] for p in element.get("geometry", []) or []]
        if len(coords) < 2:
            continue
        tags = element.get("tags", {})
        features.append({
            "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {
                "source": "OSM",
                "id": f"osm-{element.get('id')}",
                "nom": tags.get("name"),
                "largeur_m": _safe_float(tags.get("width")),
                "regime": tags.get("intermittent") and "intermittent" or "permanent",
                "strahler": None,
            },
        })
    log.info("OSM Overpass : %d troncons recuperes", len(features))
    return features


def _safe_float(value) -> float | None:
    try:
        return float(str(value).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def explode_to_projected(features: list[dict[str, Any]], src: str, dst: str) -> list[dict[str, Any]]:
    """Aplatit les multi-geometries et reprojette en CRS metrique."""
    from ..geo import reproject

    out = []
    for feat in features:
        geom = shape(feat["geometry"])
        for line in iter_linestrings(geom):
            projected = reproject(line, src, dst)
            if projected.length < 1.0:
                continue
            out.append({"geometry": projected, "properties": dict(feat["properties"])})
    return out
