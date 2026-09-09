"""Lecture du GML renvoye par les serveurs WFS qui ne proposent pas de JSON.

Le service geologique du BRGM tourne sous MapServer et refuse
"application/json" sur ses couches ("not a permitted output format") : sans
lecture du GML, ni les gites mineraux ni les anciennes mines ne sont
accessibles. Ce module reste volontairement tolerant -- espaces de noms
ignores, GML 2 comme GML 3 -- car les variantes de sortie sont nombreuses.

L'ordre des axes merite une mention. En GML 3, "EPSG:4326" impose en theorie
lat/lon, mais les serveurs ne s'y tiennent pas tous. Plutot que de parier, on
lit les coordonnees dans les deux sens et on retient celui qui place les objets
dans l'emprise demandee : le serveur a repondu a une requete bornee, ses objets
doivent y tomber.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterator
from xml.etree import ElementTree

from shapely.geometry import (LineString, MultiLineString, MultiPoint,
                              MultiPolygon, Point, Polygon)

log = logging.getLogger(__name__)

_GEOMETRIES = {"Point", "LineString", "Curve", "Polygon", "Surface",
               "MultiPoint", "MultiLineString", "MultiCurve",
               "MultiPolygon", "MultiSurface", "LinearRing"}
_IGNORES = {"boundedBy", "Envelope", "lowerCorner", "upperCorner", "Box"}


def _tag(element) -> str:
    """Nom local, espace de noms retire."""
    return element.tag.rsplit("}", 1)[-1] if "}" in element.tag else element.tag


def _nombres(texte: str) -> list[float]:
    if not texte:
        return []
    return [float(n) for n in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", texte)]


def _paires(element) -> list[tuple[float, float]]:
    """Coordonnees d'un noeud gml:pos / posList / coordinates."""
    nom = _tag(element)
    texte = (element.text or "").strip()

    if nom == "coordinates":  # GML 2 : "x,y x,y"
        separateur = element.get("ts", " ")
        decimal = element.get("cs", ",")
        paires = []
        for bloc in texte.replace("\n", separateur).split(separateur):
            if not bloc.strip():
                continue
            valeurs = _nombres(bloc.replace(decimal, " "))
            if len(valeurs) >= 2:
                paires.append((valeurs[0], valeurs[1]))
        return paires

    valeurs = _nombres(texte)
    try:
        dimension = int(element.get("srsDimension") or element.get("dimension") or 2)
    except ValueError:
        dimension = 2
    dimension = max(2, dimension)
    return [(valeurs[i], valeurs[i + 1]) for i in range(0, len(valeurs) - 1, dimension)]


def _collecter(element) -> list[list[tuple[float, float]]]:
    """Toutes les suites de coordonnees sous un noeud, dans l'ordre."""
    suites = []
    for enfant in element.iter():
        if _tag(enfant) in ("pos", "posList", "coordinates"):
            paires = _paires(enfant)
            if paires:
                suites.append(paires)
    return suites


def _construire(element, echanger: bool):
    """Geometrie shapely a partir d'un noeud geometrique GML."""
    nom = _tag(element)
    suites = _collecter(element)
    if not suites:
        return None

    if echanger:
        suites = [[(y, x) for x, y in suite] for suite in suites]

    try:
        if nom == "Point":
            return Point(suites[0][0])
        if nom == "MultiPoint":
            return MultiPoint([suite[0] for suite in suites if suite])
        if nom in ("LineString", "Curve", "LinearRing"):
            return LineString(suites[0]) if len(suites[0]) >= 2 else None
        if nom in ("MultiLineString", "MultiCurve"):
            lignes = [LineString(s) for s in suites if len(s) >= 2]
            return MultiLineString(lignes) if lignes else None
        if nom in ("Polygon", "Surface"):
            anneaux = [s for s in suites if len(s) >= 4]
            if not anneaux:
                return None
            return Polygon(anneaux[0], anneaux[1:])
        if nom in ("MultiPolygon", "MultiSurface"):
            # Chaque anneau exterieur devient un polygone : les anneaux
            # interieurs ne sont pas rattaches, ce qui suffit pour de
            # l'intersection et evite une reconstruction fragile.
            polys = [Polygon(s) for s in suites if len(s) >= 4]
            return MultiPolygon(polys) if polys else None
    except (ValueError, IndexError) as exc:
        log.debug("Geometrie GML %s illisible : %s", nom, exc)
    return None


def _noeud_geometrique(feature):
    for enfant in feature.iter():
        if _tag(enfant) in _GEOMETRIES:
            return enfant
    return None


def _proprietes(feature) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for enfant in feature:
        nom = _tag(enfant)
        if nom in _IGNORES or nom in _GEOMETRIES or nom == "msGeometry":
            continue
        if len(enfant):  # conteneur (souvent la geometrie) : on ignore
            continue
        texte = (enfant.text or "").strip()
        if texte:
            props[nom] = texte
    return props


def _features(racine) -> Iterator[Any]:
    """Noeuds d'entites, quelle que soit la version de WFS."""
    for element in racine.iter():
        if _tag(element) in ("featureMember", "member", "featureMembers"):
            for enfant in element:
                yield enfant


def _dans_emprise(geom, bbox) -> bool:
    if geom is None or geom.is_empty or bbox is None:
        return False
    minx, miny, maxx, maxy = bbox
    marge = max(maxx - minx, maxy - miny) * 0.5 + 0.01
    gx0, gy0, gx1, gy1 = geom.bounds
    return (gx1 >= minx - marge and gx0 <= maxx + marge
            and gy1 >= miny - marge and gy0 <= maxy + marge)


def parse(xml_texte: str, bbox_attendue=None) -> list[dict[str, Any]]:
    """Retourne [{geometry, properties}] au format des features GeoJSON."""
    try:
        racine = ElementTree.fromstring(xml_texte)
    except ElementTree.ParseError as exc:
        log.warning("GML illisible : %s", exc)
        return []

    noeuds = list(_features(racine))
    if not noeuds:
        return []

    # Determination de l'ordre des axes sur l'ensemble du document : on retient
    # le sens qui place le plus d'objets dans l'emprise demandee.
    echanger = False
    if bbox_attendue is not None:
        echantillon = noeuds[:25]
        scores = {}
        for essai in (False, True):
            dedans = 0
            for noeud in echantillon:
                geom_noeud = _noeud_geometrique(noeud)
                if geom_noeud is None:
                    continue
                if _dans_emprise(_construire(geom_noeud, essai), bbox_attendue):
                    dedans += 1
            scores[essai] = dedans
        if scores[True] > scores[False]:
            echanger = True
            log.info("GML : axes inverses detectes (%d objets caches contre %d).",
                     scores[True], scores[False])

    features = []
    for noeud in noeuds:
        geom_noeud = _noeud_geometrique(noeud)
        if geom_noeud is None:
            continue
        geom = _construire(geom_noeud, echanger)
        if geom is None or geom.is_empty:
            continue
        features.append({"geometry": geom, "properties": _proprietes(noeud)})

    log.info("GML : %d entites lues sur %d noeuds.", len(features), len(noeuds))
    return features
