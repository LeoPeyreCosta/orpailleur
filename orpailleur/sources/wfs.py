"""Client WFS minimal, pagine et tolerant aux differences de serveurs.

Les services francais (Geoplateforme IGN, geoservices BRGM) exposent tous du
WFS mais avec des conventions divergentes (axe des coordonnees, nom du
parametre de type, format de sortie). Ce module absorbe ces differences.
"""

from __future__ import annotations

import logging
from typing import Any, Iterator

import requests
from shapely.geometry import mapping

log = logging.getLogger(__name__)

TIMEOUT = 120
USER_AGENT = "orpailleur/0.1 (prospection alluvionnaire; open data IGN/BRGM)"

# Formats de sortie tentes dans l'ordre. Le JSON est prefere, mais MapServer
# (BRGM) le refuse sur la plupart de ses couches : sans repli GML, ni les gites
# mineraux ni les anciennes mines ne seraient accessibles. None = format par
# defaut du serveur, presque toujours du GML.
FORMATS = ["application/json", None, "GML3",
           "text/xml; subtype=gml/3.1.1", "GML2"]

# Memorise le format qui a fonctionne, par (service, couche) : inutile de
# rejouer la negociation a chaque page.
_FORMAT_RETENU: dict[tuple[str, str], tuple[str | None, bool]] = {}

# Services dont on sait deja qu'ils refusent le JSON : le reessayer sur chaque
# couche multiplierait les requetes sans rien apprendre.
_JSON_REFUSE: set[str] = set()


class WFSError(RuntimeError):
    pass


def _bbox_param(bbox: tuple[float, float, float, float], srs: str, version: str) -> str:
    """Emprise au format BBOX.

    La norme WFS 1.1.0+ prescrit l'ordre des axes defini par l'EPSG, soit
    lat/lon pour EPSG:4326. En pratique les serveurs francais interrogeables
    ici (Geoplateforme, BRGM/MapServer) attendent lon/lat, ce qu'a confirme le
    sondage : en lat/lon la Geoplateforme renvoie 200 avec zero entite, ce qui
    est un echec silencieux particulierement trompeur. On envoie donc lon/lat.
    """
    minx, miny, maxx, maxy = bbox
    return f"{minx},{miny},{maxx},{maxy},{srs}"


def fetch(
    url: str,
    typename: str,
    bbox: tuple[float, float, float, float],
    srs: str = "EPSG:4326",
    version: str = "2.0.0",
    page_size: int = 1000,
    max_features: int = 20000,
    extra_params: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Recupere les features d'une couche WFS dans une bbox, en paginant."""
    features: list[dict[str, Any]] = []
    for page in _paginate(url, typename, bbox, srs, version, page_size, max_features, extra_params):
        features.extend(page)
    log.info("WFS %s : %d entites recuperees", typename, len(features))
    return features


def _paginate(
    url: str,
    typename: str,
    bbox: tuple[float, float, float, float],
    srs: str,
    version: str,
    page_size: int,
    max_features: int,
    extra_params: dict[str, str] | None,
) -> Iterator[list[dict[str, Any]]]:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    start = 0
    type_key = "typeNames" if version.startswith("2.") else "typeName"
    count_key = "count" if version.startswith("2.") else "maxFeatures"

    while start < max_features:
        params = {
            "SERVICE": "WFS",
            "VERSION": version,
            "REQUEST": "GetFeature",
            type_key: typename,
            "outputFormat": "application/json",
            "srsName": srs,
            "BBOX": _bbox_param(bbox, srs, version),
            count_key: str(min(page_size, max_features - start)),
        }
        if version.startswith("2."):
            params["startIndex"] = str(start)
        if extra_params:
            params.update(extra_params)

        batch = _demander(session, url, typename, params, bbox)
        if not batch:
            return
        yield batch

        # WFS 1.x ne pagine pas : une seule passe.
        if not version.startswith("2.") or len(batch) < page_size:
            return
        start += len(batch)


def _demander(session, url, typename, params, bbox) -> list[dict[str, Any]]:
    """Une page de resultats, en negociant le format de sortie.

    Les serveurs annoncent mal leurs formats : plutot que de lire les
    capacites, on essaie et on retient ce qui marche.
    """
    from . import gml

    cle = (url, typename)
    if cle in _FORMAT_RETENU:
        combinaisons = [_FORMAT_RETENU[cle]]
    else:
        # Format de sortie et presence de srsName : MapServer refuse le second
        # sur les couches qu'il ne publie pas dans le CRS demande, et l'echec
        # ressemble alors a un probleme de format.
        formats = [f for f in FORMATS if not (f == "application/json" and url in _JSON_REFUSE)]
        combinaisons = [(f, True) for f in formats] + [(f, False) for f in formats]

    erreurs: list[str] = []

    for sortie, avec_srs in combinaisons:
        essai = dict(params)
        if sortie:
            essai["outputFormat"] = sortie
        else:
            essai.pop("outputFormat", None)
        if not avec_srs:
            essai.pop("srsName", None)

        etiquette = f"{sortie or 'defaut'}{'' if avec_srs else ' sans srsName'}"
        try:
            response = session.get(url, params=essai, timeout=TIMEOUT)
        except requests.RequestException as exc:
            erreurs.append(f"[{etiquette}] {type(exc).__name__}")
            continue

        if response.status_code != 200:
            erreurs.append(f"[{etiquette}] HTTP {response.status_code} : {_resume(response.text)}")
            continue

        texte = response.text
        if texte.lstrip()[:1] in "{[":
            try:
                payload = response.json()
            except ValueError:
                erreurs.append(f"[{etiquette}] JSON illisible : {_resume(texte)}")
                continue
            if "features" in payload:
                _FORMAT_RETENU[cle] = (sortie, avec_srs)
                return payload["features"]
            erreurs.append(f"[{etiquette}] JSON sans features : {_resume(texte)}")
            continue

        if "ExceptionReport" in texte or "ServiceException" in texte:
            message = _resume(texte)
            if sortie == "application/json" and "permitted output format" in message:
                # Le service ne sert pas de JSON : inutile de le redemander
                # couche apres couche.
                _JSON_REFUSE.add(url)
            erreurs.append(f"[{etiquette}] {message}")
            continue

        features = gml.parse(texte, bbox_attendue=bbox)
        if features:
            _FORMAT_RETENU[cle] = (sortie, avec_srs)
            return [{"geometry": mapping(f["geometry"]), "properties": f["properties"]}
                    for f in features]

        # Une collection valide mais vide est un resultat legitime, pas un
        # echec : la confondre avec une erreur de format ferait boucler sur
        # toutes les combinaisons et masquerait la vraie situation.
        if "FeatureCollection" in texte:
            _FORMAT_RETENU[cle] = (sortie, avec_srs)
            log.info("%s : reponse %s valide mais vide sur cette emprise.", typename, etiquette)
            return []

        erreurs.append(f"[{etiquette}] reponse non exploitable : {_resume(texte)}")

    raise WFSError(f"{typename} :\n      " + "\n      ".join(erreurs[:6]))


def _resume(texte: str) -> str:
    """Message serveur debarrasse de son balisage."""
    import re as _re
    return _re.sub(r"\s+", " ", _re.sub(r"<[^>]+>", " ", texte)).strip()[:220]


def fetch_multi(
    url: str,
    typename: str,
    bbox_wgs84: tuple[float, float, float, float],
    versions: list[str] | None = None,
    crs_candidats: list[str] | None = None,
    **kwargs: Any,
) -> list[dict[str, Any]]:
    """Interroge une couche en balayant versions et systemes de coordonnees.

    Les donnees geologiques francaises sont souvent natives en Lambert-93, et
    certains serveurs refusent une emprise exprimee autrement. Les geometries
    retournees sont systematiquement ramenees en WGS84 pour que l'appelant
    n'ait pas a se soucier du CRS ayant abouti.
    """
    from ..geo import bbox_to, reproject
    from shapely.geometry import shape

    erreurs: list[str] = []
    for crs in (crs_candidats or ["EPSG:4326", "EPSG:2154"]):
        emprise = bbox_wgs84 if crs == "EPSG:4326" else bbox_to(bbox_wgs84, "EPSG:4326", crs)
        for version in (versions or ["1.1.0", "2.0.0", "1.0.0"]):
            try:
                features = fetch(url, typename, emprise, srs=crs, version=version, **kwargs)
            except (WFSError, requests.RequestException) as exc:
                erreurs.append(f"{crs} / WFS {version} : {exc}")
                continue
            if not features:
                erreurs.append(f"{crs} / WFS {version} : reponse valide mais vide.")
                continue
            if crs != "EPSG:4326":  # ramener les geometries en WGS84
                for feat in features:
                    if feat.get("geometry"):
                        feat["geometry"] = mapping(
                            reproject(shape(feat["geometry"]), crs, "EPSG:4326"))
            log.info("%s : obtenu en %s / WFS %s (%d entites).",
                     typename, crs, version, len(features))
            return features

    if erreurs:
        raise WFSError(f"{typename} :\n      " + "\n      ".join(erreurs[:8]))
    return []


def fetch_first_available(
    url: str,
    typenames: list[str],
    bbox: tuple[float, float, float, float],
    versions: list[str] | None = None,
    **kwargs: Any,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Essaie plusieurs couches et retient la premiere qui repond avec des donnees.

    Les noms de couches et les versions supportees varient d'un service a
    l'autre ; plutot que d'echouer, on degrade et on journalise la raison en
    ERROR, afin que le diagnostic la capture (les WARNING y sont assourdis).
    """
    kwargs.pop("version", None)
    kwargs.pop("srs", None)

    for typename in typenames:
        try:
            features = fetch_multi(url, typename, bbox, versions=versions, **kwargs)
        except (WFSError, requests.RequestException) as exc:
            log.error("Couche %s :\n      %s", typename, exc)
            continue
        if features:
            return typename, features
    return None, []


def capabilities(url: str, version: str = "2.0.0", contains: str | None = None,
                 limit: int = 60) -> list[str]:
    """Noms des couches reellement publiees par un service WFS.

    Sert au diagnostic : quand un nom de couche configure ne repond pas, cette
    liste dit lequel utiliser a la place, sans avoir a ouvrir le XML a la main.
    """
    import re

    params = {"SERVICE": "WFS", "VERSION": version, "REQUEST": "GetCapabilities"}
    response = requests.get(url, params=params, timeout=TIMEOUT,
                            headers={"User-Agent": USER_AGENT})
    response.raise_for_status()

    names = re.findall(r"<(?:\w+:)?Name>([^<]+)</(?:\w+:)?Name>", response.text)
    seen, out = set(), []
    for name in names:
        name = name.strip()
        if not name or name in seen:
            continue
        if contains and contains.lower() not in name.lower():
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= limit:
            break
    return out
