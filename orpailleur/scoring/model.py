"""Agregation ponderee des criteres et classement des cibles."""

from __future__ import annotations

import logging
from typing import Any, Iterable

log = logging.getLogger(__name__)

CRITERIA = (
    "meander_inner_bend",
    "slope_break",
    "stream_power_drop",
    "confluence",
    "width_expansion",
    "low_gradient",
    "upstream_source",
    "placer_host",
    "fault_proximity",
    "confinement",
    "anomalie_geochimique",
)

LABELS = {
    "meander_inner_bend": "Intrados de meandre",
    "slope_break": "Rupture de pente",
    "stream_power_drop": "Chute de puissance",
    "confluence": "Confluence",
    "width_expansion": "Elargissement du lit",
    "low_gradient": "Pente favorable",
    "upstream_source": "Source primaire amont",
    "placer_host": "Materiau de placer",
    "fault_proximity": "Accident tectonique",
    "confinement": "Vallee encaissee",
    "anomalie_geochimique": "Anomalie geochimique amont",
}


# Les criteres ne repondent pas a la meme question, et ne doivent donc pas
# etre additionnes. DISPONIBILITE demande "de l'or peut-il arriver ici ?",
# PIEGEAGE demande "s'en depose-t-il ici ?". La premiere est une condition
# necessaire : le plus beau piege du monde ne retient rien si rien ne passe.
# `anomalie_geochimique` est le seul de ces trois criteres a *mesurer* plutot
# qu'a deduire : une teneur relevee dans le sediment du lit ne dit pas ce qu'on
# a cherche, elle dit ce qu'il y a. Les deux autres heritent du biais de
# l'inventaire des gites, qui recense les gisements exploites en roche et
# ignore les placers. Il vaut donc autant a lui seul que la source primaire.
DISPONIBILITE = ("upstream_source", "anomalie_geochimique", "fault_proximity")
PIEGEAGE = ("slope_break", "stream_power_drop", "meander_inner_bend",
            "confluence", "width_expansion", "low_gradient",
            "confinement", "placer_host")

# Part du score qui subsiste sans aucune source amont identifiee. Non nulle :
# l'inventaire des gites est incomplet, et l'absence d'indice recense n'est pas
# une preuve d'absence de mineralisation.
PLANCHER_SANS_SOURCE = 0.12

# Disponibilite retenue quand la geologie n'a pas pu etre consultee. On ne sait
# pas, ce qui n'est ni une bonne ni une mauvaise nouvelle : la note reste
# comparable entre troncons, et le champ "confiance" signale l'incertitude.
DISPONIBILITE_INCONNUE = 0.55


# Exposant de la moyenne de puissance appliquee aux criteres de piegeage.
#
# Ces criteres sont SUBSTITUABLES, non cumulatifs : un meandre piege l'or, OU
# une rupture de pente, OU une confluence, OU un resserrement de vallee. Ce
# sont des voies alternatives vers le meme resultat physique. Les moyenner
# revenait a exiger qu'un troncon soit bon sur les huit a la fois, ce qu'aucun
# troncon reel n'est : le facteur de piegeage restait plat autour de 0,15 sur
# quatre paysages pourtant radicalement differents, et aucune cible n'atteignait
# jamais le seuil.
#
# La moyenne de puissance recompense l'excellence sur un mecanisme sans exiger
# l'excellence sur tous. p=1 redonne la moyenne arithmetique, p tend vers le
# maximum quand il croit. Valeur calee sur le controle en zones connues :
# a p=3, un troncon fort sur deux mecanismes passe de 0,26 a 0,52, tandis qu'un
# troncon quelconque reste a 0,09.
EXPOSANT_PIEGEAGE = 3.0


def _moyenne_ponderee(scores: dict[str, float], weights: dict[str, float],
                      cles, exposant: float = 1.0) -> float | None:
    """Moyenne ponderee des sous-scores presents parmi `cles`, renormalisee.

    Renormaliser evite qu'un critere non calculable ne penalise mecaniquement
    tous les troncons. `exposant` > 1 donne du poids aux criteres les mieux
    notes : voir EXPOSANT_PIEGEAGE.
    """
    utilisables = {k: weights.get(k, 0.0) for k in cles
                   if scores.get(k) is not None and weights.get(k, 0.0) > 0}
    total = sum(utilisables.values())
    if total <= 0:
        return None
    if exposant == 1.0:
        return sum(scores[k] * w for k, w in utilisables.items()) / total
    somme = sum((w / total) * (max(scores[k], 0.0) ** exposant)
                for k, w in utilisables.items())
    return somme ** (1.0 / exposant)


def aggregate(scores: dict[str, float], weights: dict[str, float]) -> float:
    """Score global : qualite du piege, moderee par la disponibilite de l'or.

    Le produit, et non la somme, traduit la dependance reelle : additionner
    laisserait une belle geometrie compenser l'absence totale de source, et le
    modele recommanderait de prospecter un troncon qu'il sait sterile.
    """
    piegeage = _moyenne_ponderee(scores, weights, PIEGEAGE, EXPOSANT_PIEGEAGE)
    if piegeage is None:
        return 0.0

    # La disponibilite garde la moyenne arithmetique : ses deux criteres ne
    # sont pas deux mecanismes alternatifs mais deux regards sur la meme
    # question, dont l'un pese quatre fois l'autre.
    disponibilite = _moyenne_ponderee(scores, weights, DISPONIBILITE)
    if disponibilite is None:
        disponibilite = DISPONIBILITE_INCONNUE

    facteur = PLANCHER_SANS_SOURCE + (1.0 - PLANCHER_SANS_SOURCE) * disponibilite
    return round(piegeage * facteur, 4)


def facteurs(scores: dict[str, float], weights: dict[str, float]) -> dict[str, float | None]:
    """Les deux facteurs separement, pour pouvoir expliquer une note.

    Un troncon peut etre mal note pour deux raisons opposees -- forme mediocre,
    ou absence de source -- et la conduite a tenir n'est pas la meme.
    """
    return {
        "piegeage": _round(_moyenne_ponderee(scores, weights, PIEGEAGE, EXPOSANT_PIEGEAGE)),
        "disponibilite": _round(_moyenne_ponderee(scores, weights, DISPONIBILITE)),
    }


def _round(valeur):
    return None if valeur is None else round(valeur, 4)


def explain(scores: dict[str, float], weights: dict[str, float], top: int = 3) -> list[dict[str, Any]]:
    """Contributions dominantes, pour justifier une cible en langage clair."""
    contributions = [
        {
            "critere": key,
            "libelle": LABELS.get(key, key),
            "score": round(scores.get(key, 0.0), 3),
            "contribution": round(scores.get(key, 0.0) * weights.get(key, 0.0), 4),
        }
        for key in CRITERIA
        if scores.get(key)
    ]
    contributions.sort(key=lambda c: -c["contribution"])
    return contributions[:top]


def rank(segments: Iterable[Any], threshold: float) -> list[Any]:
    """Trie les troncons par score decroissant et retient les cibles."""
    ordered = sorted(segments, key=lambda s: -s.metrics.get("score", 0.0))
    targets = [s for s in ordered if s.metrics.get("score", 0.0) >= threshold]
    log.info("Classement : %d cibles au-dessus de %.2f sur %d troncons.",
             len(targets), threshold, len(ordered))
    return ordered


def confidence(coverage: float, has_geology: bool) -> str:
    """Qualifie la fiabilite du score d'un troncon selon les donnees reunies."""
    if coverage < 0.5:
        return "faible"
    if coverage < 0.9 or not has_geology:
        return "moyenne"
    return "bonne"
