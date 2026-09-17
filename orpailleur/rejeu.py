"""Rejouer une ponderation sur des analyses deja calculees.

Changer un poids et mesurer l'effet demandait de tout recalculer : quarante
minutes par fenetre, pres de deux heures pour la passe complete des temoins.
A ce prix, on teste deux idees par jour, et l'amelioration du modele avance au
pas.

Or rien de tout cela n'est necessaire. `aggregate()` ne lit que les sous-scores
et les poids ; les sous-scores sont deja dans le GeoJSON exporte, et ils ne
dependent pas des poids. Rejouer une ponderation est donc de l'arithmetique
pure, sans reseau : quelques secondes au lieu de deux heures.

UNE RESERVE, ET ELLE EST SERIEUSE
L'export ecrivait `0.0` pour un critere non calculable, alors que la moyenne
ponderee IGNORE ces criteres et se renormalise sur les autres. Un critere
absent rejoue comme un zero tire la moyenne vers le bas : sur le jeu de
demonstration, 0,4053 devenait 0,2511 -- trente-huit pour cent trop bas, alors
que le seuil de cible est a 0,30. La carte du bureau souffrait du meme defaut,
et affichait donc des scores faux.

L'export ecrit desormais `null`. Pour les fichiers anterieurs, l'information
reste RECUPERABLE : les deux facteurs sont exportes separement, ce qui donne
deux equations pour verifier quels criteres a zero etaient en realite absents.
On cherche la combinaison qui reproduit le facteur exporte, et l'on refuse de
rejouer un fichier qu'on ne sait pas reproduire -- mieux vaut un outil qui dit
non qu'un outil qui repond a cote.
"""

from __future__ import annotations

import logging
from itertools import combinations
from typing import Any

from .scoring import model

log = logging.getLogger(__name__)

TOLERANCE = 5e-4      # les valeurs exportees sont arrondies a quatre decimales


class RejeuImpossible(Exception):
    """Un troncon dont on ne sait pas reproduire le score exporte."""


def _facteur(scores, poids, cles, exposant=1.0):
    return model._moyenne_ponderee(scores, poids, cles, exposant)


def _retrouver_absents(props: dict[str, Any], poids: dict[str, float],
                       cles: tuple[str, ...], attendu: float | None,
                       exposant: float) -> set[str]:
    """Quels criteres a zero de cette famille etaient en realite absents ?

    On n'essaie que les criteres exportes a zero : un critere note 0,42 a
    forcement ete calcule. Le nombre de combinaisons reste donc minuscule, et
    la reponse est verifiee contre le facteur exporte -- une valeur produite
    par le pipeline, independante de ce calcul.
    """
    candidats = [c for c in cles if not props.get("s_" + c) and poids.get(c, 0) > 0]

    def essai(absents):
        scores = {c: (None if c in absents else props.get("s_" + c)) for c in cles}
        return _facteur(scores, poids, cles, exposant)

    if attendu is None:
        # Le facteur n'a pas pu etre calcule du tout : tous absents.
        return set(candidats)

    # De la combinaison la plus simple a la plus complexe : aucun absent
    # d'abord, ce qui est le cas courant.
    for taille in range(len(candidats) + 1):
        for absents in combinations(candidats, taille):
            obtenu = essai(set(absents))
            if obtenu is not None and abs(obtenu - attendu) <= TOLERANCE:
                return set(absents)
    raise RejeuImpossible(
        f"facteur exporte {attendu} irreproductible (candidats : {candidats or 'aucun'})")


def sous_scores(props: dict[str, Any], poids: dict[str, float]) -> dict[str, float | None]:
    """Sous-scores d'un troncon, criteres absents retablis a None.

    Sur un export recent, `null` porte deja l'information et rien n'est a
    deviner. Sur un export anterieur, on la reconstitue.
    """
    if any(props.get("s_" + c) is None for c in model.CRITERIA):
        return {c: props.get("s_" + c) for c in model.CRITERIA}

    absents = _retrouver_absents(props, poids, model.PIEGEAGE,
                                 props.get("piegeage"), model.EXPOSANT_PIEGEAGE)
    absents |= _retrouver_absents(props, poids, model.DISPONIBILITE,
                                  props.get("disponibilite"), 1.0)
    return {c: (None if c in absents else props.get("s_" + c)) for c in model.CRITERIA}


def rejouer(props: dict[str, Any], scores: dict[str, float | None],
            poids: dict[str, float], penalite_stagnant: float = 0.15) -> float:
    """Score d'un troncon sous une autre ponderation."""
    total = model.aggregate(scores, poids)
    if props.get("lit_stagnant"):
        total = round(total * penalite_stagnant, 4)
    return total


def preparer(geojson: dict[str, Any], penalite_stagnant: float = 0.15):
    """Retablit les sous-scores et VERIFIE qu'on reproduit l'export.

    La verification n'est pas une precaution de style : sans elle, une
    comparaison de ponderations mesurerait l'ecart entre deux erreurs de
    rejeu plutot qu'entre deux modeles.
    """
    meta = geojson.get("metadata") or {}
    poids = {c["cle"]: c["poids"] for c in meta.get("criteres", [])}
    if not poids:
        raise RejeuImpossible("le fichier ne porte pas les poids de son analyse "
                              "(metadata.criteres) : rejeu impossible.")

    prepares, ecarts = [], 0
    for f in geojson.get("features", []):
        props = f.get("properties") or {}
        if "score" not in props:
            continue
        try:
            scores = sous_scores(props, poids)
        except RejeuImpossible:
            ecarts += 1
            continue
        if abs(rejouer(props, scores, poids, penalite_stagnant) - props["score"]) > TOLERANCE:
            ecarts += 1
            continue
        prepares.append((f, props, scores))

    return {"troncons": prepares, "poids": poids, "irreproductibles": ecarts,
            "seuil": meta.get("seuil_cible"), "code": meta.get("code")}
