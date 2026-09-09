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
}


def aggregate(scores: dict[str, float], weights: dict[str, float]) -> float:
    """Somme ponderee des sous-scores presents, renormalisee sur ces seuls poids.

    Renormaliser evite qu'un critere non calculable (geologie indisponible sur
    l'emprise, par exemple) ne penalise mecaniquement tous les troncons.
    """
    usable = {k: w for k, w in weights.items() if k in scores and scores[k] is not None}
    total = sum(usable.values())
    if total <= 0:
        return 0.0
    return round(sum(scores[k] * w for k, w in usable.items()) / total, 4)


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
