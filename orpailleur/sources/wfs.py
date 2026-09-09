"""Client WFS minimal, pagine et tolerant aux differences de serveurs.

Les services francais (Geoplateforme IGN, geoservices BRGM) exposent tous du
WFS mais avec des conventions divergentes (axe des coordonnees, nom du
parametre de type, format de sortie). Ce module absorbe ces differences.
"""

from __future__ import annotations

import logging
from typing import Any, Iterator

import requests

log = logging.getLogger(__name__)

TIMEOUT = 120
USER_AGENT = "orpailleur/0.1 (prospection alluvionnaire; open data IGN/BRGM)"


class WFSError(RuntimeError):
    pass


def _bbox_param(bbox: tuple[float, float, float, float], srs: str, version: str) -> str:
    """WFS 1.1.0+ attend l'ordre lat/lon pour EPSG:4326 ; 1.0.0 attend lon/lat."""
    minx, miny, maxx, maxy = bbox
    if version.startswith("1.0"):
        return f"{minx},{miny},{maxx},{maxy},{srs}"
    if srs.upper().endswith("4326"):
        return f"{miny},{minx},{maxy},{maxx},{srs}"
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

        response = session.get(url, params=params, timeout=TIMEOUT)
        if response.status_code != 200:
            raise WFSError(
                f"{typename} : HTTP {response.status_code} depuis {url}\n"
                f"{response.text[:400]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:  # le serveur a renvoye une ExceptionReport XML
            raise WFSError(f"{typename} : reponse non-JSON ({response.text[:400]})") from exc

        batch = payload.get("features", [])
        if not batch:
            return
        yield batch

        # WFS 1.x ne pagine pas : une seule passe.
        if not version.startswith("2.") or len(batch) < page_size:
            return
        start += len(batch)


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
