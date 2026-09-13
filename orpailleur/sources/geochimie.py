"""Geochimie des sediments de lit : l'arsenic mesure, via Hub'Eau.

C'est la premiere donnee du modele qui *mesure* au lieu de deduire.

Tous les autres indices de disponibilite sont indirects : une lithologie rend
un filon plausible, un gite recense le rend certain quelque part en amont. Or
l'inventaire des gites recense ce que l'industrie a juge exploitable en roche —
un district filonien y figure exhaustivement, une riviere orpaillee depuis
l'Antiquite pratiquement pas. Le controle sur zones connues a chiffre ce biais :
vingt gites auriferes sur le district filonien de Saint-Yrieix, un seul sur le
Salat, zero sur le Gardon d'Anduze. Aucun reglage de poids ne corrige cela,
puisque le defaut est dans la donnee d'entree.

Une teneur dans le sediment du lit ne dit pas ce qu'on a cherche : elle dit ce
qu'il y a. L'arsenic est le traceur classique des mineralisations aurifers du
socle francais — l'arsenopyrite accompagne l'or dans les filons hercyniens — et
il est analyse en routine, ce que l'or n'est pas (une requete « Or » sur
Hub'Eau renvoie zero enregistrement).

Le support compte autant que le parametre. L'arsenic *dissous* dans l'eau
depend du pH, du debit et de la saison ; l'arsenic du *sediment* est la
signature du bassin qui l'a produit. Seul le support 6 est interroge.
"""

from __future__ import annotations

import logging
import math
from typing import Any

import requests
from shapely.geometry import Point
from shapely.strtree import STRtree

from ..geo import transformer

log = logging.getLogger(__name__)

# Code SANDRE du support « sediment ». Le support 3 est l'eau, et ne convient
# pas : voir l'en-tete du module.
SUPPORT_SEDIMENT = "6"

# Unites acceptees. Melanger des mg/kg a des µg/L produirait des anomalies
# imaginaires de trois ordres de grandeur.
UNITES_SEDIMENT = ("mg/kg", "mg/(kg)", "mg.kg-1", "µg/kg", "ug/kg")


# Rapport au fond qui sature la note d'anomalie. Dix fois le fond regional est
# une anomalie franche en geochimie de sediment ; au-dela, on ne distingue plus
# utilement un bon indice d'un tres bon.
SATURATION = 10.0

# Fond minimal retenu (mg/kg). Sous cette valeur, la mediane locale n'est plus
# un fond mais un bruit d'analyse, et le rapport exploserait.
FOND_PLANCHER = 5.0


class GeochimieLayer:
    """Analyses geocodees, normalisees par rapport au fond regional.

    La normalisation est *relative* et non absolue. Un seuil d'anomalie en
    mg/kg dependrait de la roche encaissante, de la granulometrie et du
    protocole d'extraction ; le rapport au fond local, lui, se lit dans la
    distribution meme des mesures. C'est la pratique de la geochimie
    d'exploration, et cela evite de coder en dur un seuil inverifiable.
    """

    def __init__(self, points: list, teneurs: list[float], stations: list[str],
                 fond: float | None = None, unite: str = ""):
        self.points = points
        self.teneurs = teneurs
        self.stations = stations
        self.fond = fond
        self.unite = unite
        self._tree = STRtree(points) if points else None

    def __len__(self) -> int:
        return len(self.points)

    def anomalie(self, teneur: float) -> float:
        """Note d'anomalie dans [0, 1], par rapport au fond regional.

        Les teneurs geochimiques se distribuent de facon log-normale : c'est
        le rapport au fond, et non l'ecart, qui fait sens. Un ordre de grandeur
        au-dessus du fond sature la note.
        """
        if not self.fond or self.fond <= 0 or teneur <= 0:
            return 0.0
        rapport = teneur / self.fond
        if rapport <= 1.0:
            return 0.0
        return min(1.0, math.log10(rapport) / math.log10(SATURATION))

    def proches(self, geom, rayon_m: float) -> list[tuple[float, str]]:
        """(note d'anomalie, station) des analyses a moins de rayon_m."""
        if self._tree is None:
            return []
        zone = geom.buffer(rayon_m)
        trouves = []
        for idx in self._tree.query(zone):
            idx = int(idx)
            if self.points[idx].distance(geom) <= rayon_m:
                trouves.append((self.anomalie(self.teneurs[idx]), self.stations[idx]))
        return trouves


def _mediane(valeurs: list[float]) -> float:
    tries = sorted(valeurs)
    milieu = len(tries) // 2
    if len(tries) % 2:
        return tries[milieu]
    return (tries[milieu - 1] + tries[milieu]) / 2.0


def _interroger(conf: dict[str, Any], bbox_wgs84, parametre: str) -> list[dict]:
    """Pagine les analyses Hub'Eau sur une emprise."""
    params = {
        "bbox": ",".join(f"{v:.6f}" for v in bbox_wgs84),
        "code_support": SUPPORT_SEDIMENT,
        "libelle_parametre": parametre,
        # Sans `fields`, le service renvoie une cinquantaine de colonnes par
        # analyse, dont aucune n'est utile ici.
        "fields": "resultat,symbole_unite,latitude,longitude,libelle_station,"
                  "date_prelevement,code_support",
        "size": str(int(conf.get("page_size", 5000))),
    }
    url = conf["url"]
    plafond = int(conf.get("max_analyses", 20000))
    sortie: list[dict] = []

    while url and len(sortie) < plafond:
        reponse = requests.get(url, params=params, timeout=float(conf.get("timeout_s", 30)))
        # 206 Partial Content : Hub'Eau l'emploie des que le resultat est
        # pagine. C'est un succes.
        if reponse.status_code not in (200, 206):
            raise requests.HTTPError(f"HTTP {reponse.status_code} : {reponse.text[:200]}")
        charge = reponse.json()
        sortie.extend(charge.get("data") or [])
        url, params = charge.get("next"), None   # `next` porte deja la requete
    return sortie[:plafond]


def fetch(cfg, bbox_wgs84, projected_crs: str) -> GeochimieLayer:
    conf = cfg.section("sources.geochimie")
    if not conf or not conf.get("url") or not conf.get("actif", True):
        return GeochimieLayer([], [], [])

    parametre = conf.get("parametre", "Arsenic")
    try:
        analyses = _interroger(conf, bbox_wgs84, parametre)
    except (requests.RequestException, ValueError) as exc:
        log.warning("Geochimie indisponible (%s) : le critere restera inconnu.",
                    str(exc)[:200])
        return GeochimieLayer([], [], [])

    # Les analyses s'accumulent par station sur plusieurs decennies : cinquante
    # mille pour un seul departement, pour quelques centaines de points de
    # prelevement. On regroupe par station et on retient la *mediane* de ses
    # analyses -- la teneur d'un sediment de lit ne varie pas d'annee en annee,
    # et une mesure isolee tres haute est plus souvent une contamination qu'une
    # decouverte.
    par_station: dict[tuple, list[float]] = {}
    noms: dict[tuple, str] = {}
    unites: set[str] = set()
    for analyse in analyses:
        try:
            valeur = float(analyse.get("resultat"))
            lon = float(analyse.get("longitude"))
            lat = float(analyse.get("latitude"))
        except (TypeError, ValueError):
            continue
        if valeur <= 0:
            continue
        unite = str(analyse.get("symbole_unite") or "").strip()
        if unite and unite not in UNITES_SEDIMENT:
            continue
        cle = (round(lon, 5), round(lat, 5))
        par_station.setdefault(cle, []).append(valeur)
        noms.setdefault(cle, str(analyse.get("libelle_station") or ""))
        unites.add(unite)

    tr = transformer("EPSG:4326", projected_crs)
    points, teneurs, stations = [], [], []
    for (lon, lat), valeurs in par_station.items():
        x, y = tr.transform(lon, lat)
        points.append(Point(x, y))
        teneurs.append(_mediane(valeurs))
        stations.append(noms[(lon, lat)])

    if not points:
        log.info("Geochimie : aucune analyse de sediment exploitable sur l'emprise.")
        return GeochimieLayer([], [], [])

    fond = max(FOND_PLANCHER, _mediane(teneurs))
    log.info("Geochimie : %d analyse(s) de %s dans le sediment sur %d station(s), "
             "fond regional %.1f %s (mediane des stations).",
             len(analyses), parametre.lower(), len(points), fond,
             next(iter(unites), ""))
    return GeochimieLayer(points, teneurs, stations, fond, next(iter(unites), ""))
