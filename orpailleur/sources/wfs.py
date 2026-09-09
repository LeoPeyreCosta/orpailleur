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
FORMATS = ["application/json", None, "GML3", "GML2"]

# Memorise le format qui a fonctionne, par (service, couche) : inutile de
# rejouer la negociation a chaque page.
_FORMAT_RETENU: dict[tuple[str, str], str | None] = {}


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
    candidats = [_FORMAT_RETENU[cle]] if cle in _FORMAT_RETENU else FORMATS
    derniere_erreur = ""

    for sortie in candidats:
        essai = dict(params)
        if sortie:
            essai["outputFormat"] = sortie
        else:
            essai.pop("outputFormat", None)

        response = session.get(url, params=essai, timeout=TIMEOUT)
        if response.status_code != 200:
            derniere_erreur = f"HTTP {response.status_code} : {_resume(response.text)}"
            continue

        texte = response.text
        if sortie == "application/json" or texte.lstrip()[:1] in "{[":
            try:
                payload = response.json()
            except ValueError:
                derniere_erreur = f"JSON illisible : {_resume(texte)}"
                continue
            if "features" in payload:
                _FORMAT_RETENU[cle] = sortie
                return payload["features"]
            derniere_erreur = f"JSON sans features : {_resume(texte)}"
            continue

        if "ExceptionReport" in texte or "ServiceException" in texte:
            derniere_erreur = _resume(texte)
            continue

        features = gml.parse(texte, bbox_attendue=bbox)
        if features:
            _FORMAT_RETENU[cle] = sortie
            return [{"geometry": mapping(f["geometry"]), "properties": f["properties"]}
                    for f in features]
        derniere_erreur = derniere_erreur or "GML sans entite exploitable"

    if derniere_erreur:
        raise WFSError(f"{typename} : {derniere_erreur}")
    return []


def _resume(texte: str) -> str:
    """Message serveur debarrasse de son balisage."""
    import re as _re
    return _re.sub(r"\s+", " ", _re.sub(r"<[^>]+>", " ", texte)).strip()[:220]


def fetch_first_available(
    url: str,
    typenames: list[str],
    bbox: tuple[float, float, float, float],
    **kwargs: Any,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Essaie plusieurs couches et retient la premiere qui repond avec des donnees.

    Les noms de couches BRGM evoluent ; plutot que d'echouer, on degrade vers la
    couche suivante en journalisant la raison.
    """
    for typename in typenames:
        try:
            features = fetch(url, typename, bbox, **kwargs)
        except (WFSError, requests.RequestException) as exc:
            log.warning("Couche %s indisponible (%s), essai suivant.", typename, exc)
            continue
        if features:
            return typename, features
        log.warning("Couche %s : aucune entite dans l'emprise, essai suivant.", typename)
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
