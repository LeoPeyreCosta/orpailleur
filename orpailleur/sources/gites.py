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

import requests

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

    def __init__(self, geometries: list, classes: list[str], etiquettes: list[str],
                 champs: list[dict] | None = None):
        self.geometries = geometries
        self.classes = classes
        self.etiquettes = etiquettes
        # Proprietes brutes conservees telles quelles : la fiche de la carte
        # doit pouvoir les presenter une par une, et non une chaine deja mise
        # en forme dont on ne peut plus rien extraire.
        self.champs = champs if champs is not None else [{} for _ in geometries]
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

    def dans_secteur(self, secteur, reference) -> list[tuple[str, str, float]]:
        """(classe, etiquette, distance a `reference`) des occurrences du secteur.

        Sert au contexte regional : la distance compte, puisqu'un gite situe a
        vingt kilometres en amont ne pese pas comme un gite au bord du lit.
        """
        if self._tree is None:
            return []
        trouves = []
        for idx in self._tree.query(secteur):
            idx = int(idx)
            geom = self.geometries[idx]
            if geom.intersects(secteur):
                trouves.append((self.classes[idx], self.etiquettes[idx],
                                float(geom.distance(reference))))
        return trouves


# Champs porteurs de sens, dans l'ordre ou on souhaite les lire.
_CHAMPS_ETIQUETTE = ("nom_gite", "nom_site", "c_substance", "substance",
                     "c_type", "c_gito", "taille", "production", "ressources",
                     "potentiel", "c_exploit")

# Champs susceptibles d'identifier une occurrence de facon stable.
_CHAMPS_IDENTITE = ("id_site", "id_unique", "identifiant", "id_exploitation",
                    "gid", "nom_gite", "nom_site")


def _etiquette(props: dict[str, Any]) -> str:
    """Libelle lisible : nom, substance, puis indications d'importance."""
    morceaux = []
    for cle in _CHAMPS_ETIQUETTE:
        for reelle, valeur in _valeurs_textuelles(props):
            if reelle.lower() == cle and valeur.strip() not in ("", "-", "0"):
                morceaux.append(f"{reelle}={valeur}")
                break
    if not morceaux:
        morceaux = [f"{k}={v}" for k, v in list(_valeurs_textuelles(props))[:3]]
    return " | ".join(morceaux)[:220]


def _identite(props: dict[str, Any]) -> str | None:
    for cle in _CHAMPS_IDENTITE:
        for reelle, valeur in props.items():
            if reelle.lower() == cle and str(valeur).strip():
                return f"{cle}:{valeur}"
    return None


def fetch(cfg, bbox_wgs84, projected_crs: str) -> OccurrenceLayer:
    conf = cfg.section("sources.occurrences")
    if not conf or not conf.get("url"):
        return OccurrenceLayer([], [], [])

    # Les couches _PT et _EMP decrivent les memes objets, en point et en
    # emprise : les cumuler reviendrait a compter chaque gite deux fois et a
    # doubler la taille de l'index. On dedoublonne sur l'identifiant, en
    # gardant l'emprise quand elle existe -- une surface renseigne mieux une
    # distance qu'un point.
    retenues: dict[str, tuple[Any, str, str]] = {}
    anonymes: list[tuple[Any, str, str]] = []
    champs_vus: set[str] = set()

    for entree in conf.get("couches", []):
        typename = entree.get("typename")
        genre = entree.get("genre", "gite")  # "gite" ou "mine"
        if not typename:
            continue
        try:
            feats = wfs.fetch_multi(
                url=conf["url"], typename=typename, bbox_wgs84=bbox_wgs84,
                versions=conf.get("versions"), page_size=500, max_features=3000)
        except (wfs.WFSError, requests.RequestException) as exc:
            log.warning("Couche %s :\n      %s", typename, str(exc)[:600])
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
            entree = (geom,
                      f"{genre}_or" if est_aurifere(props) else f"{genre}_autre",
                      _etiquette(props), dict(props))
            identite = _identite(props)
            if identite is None:
                anonymes.append(entree)
                continue
            ancienne = retenues.get(identite)
            if ancienne is None or geom.area > ancienne[0].area:
                retenues[identite] = entree

        log.info("Occurrences %s : %d objets distincts a ce stade.",
                 typename, len(retenues) + len(anonymes))

    entrees = list(retenues.values()) + anonymes
    couche = OccurrenceLayer([e[0] for e in entrees], [e[1] for e in entrees],
                             [e[2] for e in entrees], [e[3] for e in entrees])
    if champs_vus:
        log.info("Champs rencontres dans les couches d'occurrences : %s",
                 ", ".join(sorted(champs_vus)[:25]))
    if len(couche):
        log.info("Occurrences : %d au total, dont %d auriferes.",
                 len(couche), couche.nb_aurifere)
    return couche
