"""Gites mineraux et anciennes mines recenses par le BRGM.

C'est l'indice le plus fort dont dispose l'outil. Une lithologie favorable dit
"un filon est possible ici" ; un gite recense dit "il y en a un". Une ancienne
mine dit davantage encore : la mineralisation existait, elle etait assez riche
pour etre exploitee, et elle affleurait -- donc elle a ete exposee a l'erosion,
qui est precisement ce qui alimente un placer.

Le schema exact de ces couches n'est pas documente de facon stable ; plutot que
de coder en dur un nom de champ, on balaie toutes les valeurs textuelles a la
recherche d'une signature de substance.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from shapely.geometry import shape
from shapely.strtree import STRtree

from ..geo import reproject
from . import wfs

log = logging.getLogger(__name__)

# "Au" est le symbole chimique ; "aurif" couvre aurifere/auriferous ; "gold"
# apparait dans les jeux traduits. Le francais "or" est traite a part : c'est un
# mot trop courant pour etre cherche partout.
_MOTIFS_OR = ("aurif", "gold")
_CHAMPS_SUBSTANCE = ("subst", "ressource", "exploit", "mineralis", "typo", "gite", "metal")


def _valeurs_textuelles(props: dict[str, Any]):
    for cle, valeur in props.items():
        if isinstance(valeur, str) and valeur.strip():
            yield cle, valeur


def est_aurifere(props: dict[str, Any]) -> bool:
    """L'occurrence mentionne-t-elle l'or ?"""
    for cle, valeur in _valeurs_textuelles(props):
        bas = valeur.lower()
        if any(motif in bas for motif in _MOTIFS_OR):
            return True
        # Symbole chimique : jeton isole, pour ne pas confondre avec un mot
        # quelconque contenant "au" (eau, chateau, ruisseau...).
        jetons = [j for j in re.split(r"[^A-Za-z]+", valeur) if j]
        if any(j == "Au" for j in jetons):
            return True
        # "Or" seul, uniquement dans un champ qui parle bien de substance.
        if any(marque in cle.lower() for marque in _CHAMPS_SUBSTANCE):
            if any(j.lower() == "or" for j in jetons):
                return True
    return False


class OccurrenceLayer:
    """Index spatial des gites et mines, avec leur nature."""

    def __init__(self, geometries: list, classes: list[str], etiquettes: list[str]):
        self.geometries = geometries
        self.classes = classes
        self.etiquettes = etiquettes
        self._tree = STRtree(geometries) if geometries else None

    def __len__(self) -> int:
        return len(self.geometries)

    @property
    def nb_aurifere(self) -> int:
        return sum(1 for c in self.classes if c.endswith("_or"))

    def proches(self, geom, distance_m: float) -> list[tuple[str, str]]:
        """(classe, etiquette) des occurrences a moins de distance_m."""
        if self._tree is None:
            return []
        zone = geom.buffer(distance_m)
        trouves = []
        for idx in self._tree.query(zone):
            idx = int(idx)
            if self.geometries[idx].distance(geom) <= distance_m:
                trouves.append((self.classes[idx], self.etiquettes[idx]))
        return trouves


def _etiquette(props: dict[str, Any]) -> str:
    """Libelle lisible, construit a partir des champs les plus parlants."""
    morceaux = []
    for cle, valeur in _valeurs_textuelles(props):
        if any(m in cle.lower() for m in ("nom", "subst", "typo", "commune", "gite")):
            morceaux.append(f"{cle}={valeur}")
    if not morceaux:
        morceaux = [f"{k}={v}" for k, v in list(_valeurs_textuelles(props))[:3]]
    return " | ".join(morceaux)[:200]


def fetch(cfg, bbox_wgs84, projected_crs: str) -> OccurrenceLayer:
    conf = cfg.section("sources.occurrences")
    if not conf or not conf.get("url"):
        return OccurrenceLayer([], [], [])

    geometries, classes, etiquettes = [], [], []
    champs_vus: set[str] = set()

    for entree in conf.get("couches", []):
        typename = entree.get("typename")
        genre = entree.get("genre", "gite")  # "gite" ou "mine"
        if not typename:
            continue
        try:
            feats = wfs.fetch(
                url=conf["url"], typename=typename, bbox=bbox_wgs84, srs="EPSG:4326",
                version=conf.get("version", "1.1.0"), page_size=500, max_features=3000)
        except (wfs.WFSError, Exception) as exc:  # noqa: BLE001 - service tiers
            log.warning("Couche %s indisponible (%s).", typename, str(exc)[:160])
            continue

        for feat in feats:
            if not feat.get("geometry"):
                continue
            props = feat.get("properties") or {}
            champs_vus.update(props)
            try:
                geom = reproject(shape(feat["geometry"]), "EPSG:4326", projected_crs)
            except Exception:  # noqa: BLE001 - geometrie source douteuse
                continue
            if geom.is_empty:
                continue
            or_present = est_aurifere(props)
            geometries.append(geom)
            classes.append(f"{genre}_or" if or_present else f"{genre}_autre")
            etiquettes.append(_etiquette(props))

        log.info("Occurrences %s : %d objets cumules.", typename, len(geometries))

    couche = OccurrenceLayer(geometries, classes, etiquettes)
    if champs_vus:
        log.info("Champs rencontres dans les couches d'occurrences : %s",
                 ", ".join(sorted(champs_vus)[:25]))
    if len(couche):
        log.info("Occurrences : %d au total, dont %d auriferes.",
                 len(couche), couche.nb_aurifere)
    return couche
