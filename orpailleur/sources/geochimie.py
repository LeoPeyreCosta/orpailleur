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

# Conversion des unites vers le mg/kg.
#
# Deux pieges de fond. Melanger des masses par masse a des masses par volume
# compare une teneur de sediment a une concentration dans l'eau ; melanger des
# mg/kg a des µg/kg est la meme erreur d'un facteur mille, en plus discrete.
#
# Mais le piege pratique etait ailleurs, et trois versions de ce module s'y
# sont prises. Une table de libelles ecrite de memoire rejette tout en silence
# des que la forme reelle differe d'un caractere. Les formes que Hub'Eau
# renvoie sont « mg/(kg MS) », « mg(As)/kg » et « µg/(kg MS) » : l'element
# dose figure entre parentheses au numerateur, et le conditionnement entre
# parentheses au denominateur. Aucune n'etait prevue.
#
# On analyse donc l'unite au lieu de la reconnaitre : les parentheses ne sont
# que de la ponctuation, on cherche un mot de masse de chaque cote de la barre.
_MASSE_EN_MG = {"ng": 1e-6, "µg": 1e-3, "ug": 1e-3, "mcg": 1e-3,
                "mg": 1.0, "g": 1e3, "kg": 1e6}
_MASSE_EN_KG = {"mg": 1e-6, "g": 1e-3, "kg": 1.0, "t": 1e3}
_VOLUMES = ("l", "ml", "cl", "dl", "dm3", "cm3", "m3")

# Unites sans dimension explicite, courantes en geochimie.
_SANS_DIMENSION = {"ppm": 1.0, "ppb": 0.001, "ppt": 1e-6, "%": 1e4, "g/100g": 1e4}


def _mots(texte: str) -> list[str]:
    """Decoupe une unite en mots, les parentheses valant separateur."""
    for caractere in "()[]{}.,":
        texte = texte.replace(caractere, " ")
    return [m for m in texte.split() if m]


def facteur_unite(brut: str | None) -> float | None:
    """Facteur de conversion vers le mg/kg, ou None si l'unite ne convient pas.

    Une unite absente vaut 1.0 : le support 6 garantit deja un sediment, et
    ecarter une analyse au seul motif que son libelle est vide ferait perdre
    de la donnee bonne.
    """
    texte = (brut or "").strip().lower()
    if not texte:
        return 1.0
    if texte in _SANS_DIMENSION:
        return _SANS_DIMENSION[texte]

    numerateur, _, denominateur = texte.partition("/")
    mots_num = _mots(numerateur)
    # Sans barre de fraction, un mot suffixe « -1 » porte le denominateur :
    # « mg.kg-1 » se lit comme « mg/kg ».
    if not denominateur:
        inverses = [m for m in mots_num if m.endswith("-1")]
        mots_num = [m for m in mots_num if not m.endswith("-1")]
        mots_den = [m[:-2] for m in inverses]
    else:
        mots_den = _mots(denominateur)

    # Une masse par volume ne decrit pas un sediment, quel que soit le support
    # declare par le service.
    if any(mot in _VOLUMES for mot in mots_den):
        return None

    masse_num = next((_MASSE_EN_MG[m] for m in mots_num if m in _MASSE_EN_MG), None)
    if masse_num is None:
        return None
    # Denominateur implicite : le kilogramme, seule masse de reference pour un
    # sediment.
    masse_den = next((_MASSE_EN_KG[m] for m in mots_den if m in _MASSE_EN_KG), 1.0)
    if masse_den <= 0:
        return None
    return masse_num / masse_den


# Rapport au fond qui sature la note d'anomalie. Dix fois le fond regional est
# une anomalie franche en geochimie de sediment ; au-dela, on ne distingue plus
# utilement un bon indice d'un tres bon.
SATURATION = 10.0

# Fond minimal retenu (mg/kg). Sous cette valeur, la mediane locale n'est plus
# un fond mais un bruit d'analyse, et le rapport exploserait.
FOND_PLANCHER = 5.0

# Nombre de stations sous lequel on renonce a parler de fond regional.
#
# Le fond est une mediane : sur trois points, ce n'est pas une statistique mais
# un tirage. Le controle l'a montre en grandeur reelle -- Saint-Yrieix donnait
# 13,2 mg/kg sur 29 stations, puis 5,0 sur 3, c'est-a-dire le plancher. Un fond
# effondre rend anomal tout sediment ordinaire, et le critere fabrique alors
# des cibles au lieu d'en trouver. Mieux vaut se taire.
MIN_STATIONS_FOND = 10


class GeochimieLayer:
    """Analyses geocodees, normalisees par rapport au fond regional.

    La normalisation est *relative* et non absolue. Un seuil d'anomalie en
    mg/kg dependrait de la roche encaissante, de la granulometrie et du
    protocole d'extraction ; le rapport au fond local, lui, se lit dans la
    distribution meme des mesures. C'est la pratique de la geochimie
    d'exploration, et cela evite de coder en dur un seuil inverifiable.
    """

    def __init__(self, points: list, teneurs: list[float], stations: list[str],
                 fond: float | None = None, unite: str = "", n_analyses: int = 0):
        self.n_analyses = n_analyses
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


# Rapport au fond en deca duquel une mesure ne renseigne rien.
#
# L'arsenic est un *traceur* de l'or, non l'or lui-meme. Une anomalie franche
# designe une mineralisation en amont ; une teneur de fond n'exclut rien, parce
# que l'or existe sans arsenic, qu'une station represente tout un sous-bassin,
# et que la teneur d'un sediment depend de la granulometrie et du protocole
# d'extraction autant que de la roche.
#
# Compter une mesure de fond comme une preuve d'absence revenait a ce que le
# silence d'un indice indirect annule un gite aurifere recense. C'est l'erreur
# deja commise deux fois dans ce projet -- sur les bassins amont tronques, puis
# sur les troncons non echantillonnes -- et c'est la meme : l'absence de preuve
# n'est pas la preuve de l'absence.
SEUIL_INFORMATIF = 0.15   # environ 40 % au-dessus du fond regional


def note_utile(anomalie: float) -> float | None:
    """Note de critere pour une anomalie, ou None si elle ne renseigne rien.

    Tout ce qui est retenu est une preuve *positive*, d'intensite variable : la
    note s'etale donc de 0,5 -- anomalie a peine marquee, ni credit ni
    penalite -- a 1,0 pour une anomalie franche. Une mesure de fond ne produit
    pas un zero mais une absence de critere, que le modele traite comme une
    inconnue et non comme une sterilite.
    """
    if anomalie < SEUIL_INFORMATIF:
        return None
    return round(0.5 + 0.5 * (anomalie - SEUIL_INFORMATIF) / (1.0 - SEUIL_INFORMATIF), 4)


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
    # Comptes de rejet. La liste d'unites acceptees a ete ecrite sans
    # verification : si elle est fausse, elle rejette tout en silence. Mieux
    # vaut que le journal le dise que de laisser croire a une absence de
    # donnee.
    rejets = {"illisible": 0, "nulle": 0, "unite": 0}
    unites_rejetees: set[str] = set()
    for analyse in analyses:
        try:
            valeur = float(analyse.get("resultat"))
            lon = float(analyse.get("longitude"))
            lat = float(analyse.get("latitude"))
        except (TypeError, ValueError):
            rejets["illisible"] += 1
            continue
        if valeur <= 0:
            rejets["nulle"] += 1
            continue
        unite = str(analyse.get("symbole_unite") or "").strip()
        facteur = facteur_unite(unite)
        if facteur is None:
            rejets["unite"] += 1
            unites_rejetees.add(unite)
            continue
        cle = (round(lon, 5), round(lat, 5))
        par_station.setdefault(cle, []).append(valeur * facteur)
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
        # Un critere muet doit dire pourquoi il l'est. Le distinguo compte :
        # zero enregistrement renvoye est un probleme de couverture ou de
        # filtre, des enregistrements tous rejetes est un bogue de ce module.
        if not analyses:
            log.warning("Geochimie : le service n'a renvoye aucune analyse de "
                        "%s sur support sediment pour cette emprise. Critere inconnu.",
                        parametre.lower())
        else:
            log.warning("Geochimie : %d analyse(s) renvoyee(s), toutes rejetees "
                        "(%d illisible(s), %d nulle(s), %d unite(s) inattendue(s) : %s). "
                        "Critere inconnu.", len(analyses), rejets["illisible"],
                        rejets["nulle"], rejets["unite"],
                        ", ".join(sorted(unites_rejetees)[:5]) or "-")
        return GeochimieLayer([], [], [])

    if len(points) < MIN_STATIONS_FOND:
        log.warning("Geochimie : %d station(s) seulement (%d analyse(s)) sur cette "
                    "emprise, il en faut %d pour etablir un fond regional. "
                    "Critere inconnu plutot que fonde sur un tirage.",
                    len(points), len(analyses), MIN_STATIONS_FOND)
        return GeochimieLayer([], [], [], n_analyses=len(analyses))

    fond = max(FOND_PLANCHER, _mediane(teneurs))
    if rejets["unite"]:
        log.warning("Geochimie : %d analyse(s) ecartee(s) pour unite inattendue (%s). "
                    "Verifier UNITES_SEDIMENT.", rejets["unite"],
                    ", ".join(sorted(unites_rejetees)[:5]))
    log.info("Geochimie : %d analyse(s) de %s dans le sediment sur %d station(s), "
             "fond regional %.1f %s (mediane des stations).",
             len(analyses), parametre.lower(), len(points), fond,
             next(iter(unites), ""))
    return GeochimieLayer(points, teneurs, stations, fond, next(iter(unites), ""),
                          n_analyses=len(analyses))
