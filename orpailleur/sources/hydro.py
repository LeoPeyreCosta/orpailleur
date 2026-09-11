"""Acquisition du reseau hydrographique.

Source primaire : BD TOPO (IGN) via la Geoplateforme, la plus fine et la mieux
attribuee pour la France metropolitaine. Repli : OpenStreetMap via Overpass,
qui couvre le monde entier mais sans largeur ni regime fiables.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import requests
from shapely.geometry import shape

from ..geo import bbox_to, iter_linestrings
from . import wfs

log = logging.getLogger(__name__)

# Valeurs de l'attribut BD TOPO "position_par_rapport_au_sol" a rejeter :
# un troncon souterrain ne se prospecte pas.
_UNDERGROUND = {"-1", "-2", "-3"}

# Natures ecartees, comparees a l'identique et non par sous-chaine.
#
# Le filtre precedent cherchait "canal" dans la nature, ce qui supprimait aussi
# les "Ecoulement canalise" -- des rivieres bien reelles dont les berges ont ete
# amenagees. Un fleuve traverse des villes et des biefs recalibres, un ruisseau
# de tete de bassin non : le filtre effacait donc en priorite les grands cours
# d'eau, ceux-la memes qu'on cherchait a evaluer.
_NATURES_EXCLUES = {
    "canal", "aqueduc", "conduite forcee", "conduite forcée",
    "conduit force", "conduit forcé", "buse",
}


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
    conf["_rejets"] = {}
    raw = wfs.fetch(
        url=conf["url"],
        typename=conf["typename"],
        bbox=bbox,
        srs="EPSG:4326",
        version=conf.get("version", "2.0.0"),
        page_size=int(conf.get("page_size", 1000)),
        max_features=int(conf.get("max_features", 20000)),
    )
    gardes = [f for f in (_normalise_bdtopo(x, conf) for x in raw) if f]

    rejets = conf.get("_rejets", {})
    ecartes = {m: n for m, n in rejets.items() if "conserve" not in m}
    if ecartes:
        detail = ", ".join(f"{n} {m}" for m, n in sorted(ecartes.items(), key=lambda t: -t[1]))
        log.info("BD TOPO : %d troncons retenus, %d ecartes (%s).",
                 len(gardes), sum(ecartes.values()), detail)
    else:
        log.info("BD TOPO : %d troncons retenus, aucun ecarte.", len(gardes))
    if rejets.get("fictif (conserve)"):
        log.info("BD TOPO : %d troncons fictifs conserves pour la continuite du reseau.",
                 rejets["fictif (conserve)"])
    return gardes


def _normalise_bdtopo(feat: dict[str, Any], conf: dict) -> dict[str, Any] | None:
    props = feat.get("properties") or {}

    fictif = str(props.get("fictif", "")).lower() in ("true", "oui", "1")

    if str(props.get("position_par_rapport_au_sol", "0")) in _UNDERGROUND:
        _compter(conf, "souterrain")
        return None

    nature = str(props.get("nature", "") or "").strip().lower()
    if conf.get("keep_only_natural", True) and nature in _NATURES_EXCLUES:
        _compter(conf, f"nature ecartee : {nature}")
        return None

    geom = feat.get("geometry")
    if not geom:
        _compter(conf, "sans geometrie")
        return None
    if fictif:
        _compter(conf, "fictif (conserve)")

    return {
        "geometry": geom,
        "properties": {
            "source": "BDTOPO",
            "id": props.get("cleabs") or props.get("id"),
            "nom": props.get("cpx_toponyme_de_cours_d_eau") or props.get("nom_cours_d_eau") or None,
            "largeur_m": _parse_width(props),
            "regime": props.get("persistance") or props.get("regime"),
            "strahler": _parse_int(props.get("strahler") or props.get("numero_d_ordre")),
            "nature": props.get("nature"),
            # Les troncons fictifs assurent la continuite du reseau a travers
            # les plans d'eau. Les supprimer coupait le graphe : en aval d'une
            # retenue, le cumul amont repartait de zero, faussant du meme coup
            # la dilution et la detection des confluences. Ils sont conserves
            # et signales, a charge des criteres d'en tenir compte.
            "fictif": fictif,
        },
    }


def _compter(conf: dict, motif: str) -> None:
    """Tient le compte des rejets, pour que le tri cesse d'etre silencieux."""
    conf.setdefault("_rejets", {})
    conf["_rejets"][motif] = conf["_rejets"].get(motif, 0) + 1


def _parse_width(props: dict) -> float | None:
    """Largeur du lit (m).

    La BD TOPO l'exprime en classes textuelles ("Entre 5 et 15 metres") plutot
    qu'en valeur. On lit tout champ dont le nom evoque la largeur, on tente
    d'abord une valeur numerique, puis on extrait les bornes de la classe pour
    en prendre le milieu -- plus robuste qu'une table de libelles exacts, que la
    moindre variation d'accent ou de casse mettrait en defaut.
    """
    value = None
    for cle in ("classe_de_largeur", "largeur", "largeur_reelle", "largeur_moyenne"):
        if props.get(cle) not in (None, ""):
            value = props[cle]
            break
    if value is None:  # dernier recours : n'importe quel champ "largeur"
        for cle, brut in props.items():
            if "largeur" in cle.lower() and brut not in (None, ""):
                value = brut
                break
    if value in (None, ""):
        return None

    try:
        width = float(value)
        return width if width > 0 else None
    except (TypeError, ValueError):
        pass

    texte = str(value).lower()
    if "sans objet" in texte:
        return None
    bornes = [float(n) for n in re.findall(r"\d+(?:[.,]\d+)?", texte.replace(",", "."))]
    if len(bornes) >= 2:
        return (bornes[0] + bornes[1]) / 2.0
    if len(bornes) == 1:
        # "Plus de 50 metres" : on majore raisonnablement.
        return bornes[0] * 1.2 if "plus" in texte else bornes[0]
    return None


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
