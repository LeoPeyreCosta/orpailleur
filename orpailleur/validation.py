"""Evaluation du modele contre des occurrences connues.

Le piege de toute validation ici est la circularite. Le score utilise les
gites recenses en entree : constater qu'il note bien a proximite des gites ne
demontre donc rien. Une evaluation honnete suppose deux precautions.

D'abord separer les roles. Un gite filonien est une *source* d'or, une
information dont le modele se sert legitimement. Un ancien travail
alluvionnaire est une *preuve* qu'on a extrait de l'or du lit a cet endroit :
c'est une verite de terrain, et elle doit rester hors du calcul.

Ensuite evaluer sur le facteur de piegeage seul, qui ne doit rien a la
geologie. S'il classe les anciens travaux au-dessus du lot, la geomorphologie
du modele capte quelque chose de reel. Sinon, elle decrit surtout le hasard.
"""

from __future__ import annotations

import logging
from typing import Any, Sequence

from shapely.geometry import shape
from shapely.strtree import STRtree

from .geo import load_geojson, reproject

log = logging.getLogger(__name__)

# Un ancien travail au-dela de cette distance d'un troncon analyse n'est pas
# rattachable : il portait peut-etre sur une terrasse hors du reseau actuel.
DISTANCE_RATTACHEMENT_M = 400.0

# Distance au lit en deca de laquelle une occurrence aurifere est tenue pour
# alluvionnaire.
#
# Le discriminant devrait etre le champ de morphologie du gite, mais la
# nomenclature BRGM est diffusee en codes numeriques (c_morpho vaut 20, 1, 22...)
# dont les tables de correspondance ne sont pas publiees. On se rabat donc sur
# la geometrie : un travail alluvionnaire se situe dans le fond de vallee, la ou
# le cours d'eau a depose sa charge, tandis qu'un gite filonien est dans le
# socle et peut affleurer n'importe ou sur le versant.
#
# C'est un substitut, pas une classification. Il se trompe sur un filon qui
# affleure precisement dans le lit -- cas reel, mais minoritaire.
DISTANCE_ALLUVIAL_M = 60.0

# Motifs textuels, utilises si la nomenclature devient un jour lisible.
MOTIFS_ALLUVIAL = ("alluv", "placer", "eluv", "colluv", "detri", "paleoplacer")


def est_alluvial(detail: str) -> bool:
    return any(motif in (detail or "").lower() for motif in MOTIFS_ALLUVIAL)


def _percentile(valeur: float, distribution: Sequence[float]) -> float:
    """Rang relatif d'une valeur dans une distribution, entre 0 et 1."""
    if not distribution:
        return 0.0
    inferieurs = sum(1 for v in distribution if v < valeur)
    return inferieurs / len(distribution)


def evaluer(segments_geojson, gites_geojson, champ: str = "piegeage",
            projected: str = "EPSG:2154") -> dict[str, Any]:
    """Confronte un champ de score aux occurrences alluvionnaires connues."""
    segments = load_geojson(segments_geojson)
    gites = load_geojson(gites_geojson)
    if not segments:
        raise ValueError("Aucun troncon dans le fichier de resultats.")

    geometries, notes = [], []
    for feat in segments:
        note = feat["properties"].get(champ)
        if note is None:
            continue
        geometries.append(reproject(shape(feat["geometry"]), "EPSG:4326", projected))
        notes.append(float(note))
    if not geometries:
        raise ValueError(f"Aucun troncon ne porte le champ '{champ}'.")

    arbre = STRtree(geometries)

    temoins, hors_portee, non_alluviaux = [], 0, 0
    for feat in gites:
        props = feat["properties"]
        if not props.get("aurifere"):
            continue
        point = reproject(shape(feat["geometry"]), "EPSG:4326", projected)
        idx = arbre.nearest(point)
        if idx is None:
            continue
        idx = int(idx)
        distance = geometries[idx].distance(point)

        if distance > DISTANCE_RATTACHEMENT_M:
            hors_portee += 1
            continue
        # Dans le lit, ou libelle explicitement alluvionnaire si la
        # nomenclature le permet un jour.
        texte = f"{props.get('detail', '')} {props.get('nom', '')}"
        if distance > DISTANCE_ALLUVIAL_M and not est_alluvial(texte):
            non_alluviaux += 1
            continue

        temoins.append({
            "nom": props.get("nom"),
            "distance_m": round(distance),
            "note": notes[idx],
            "rang": _percentile(notes[idx], notes),
        })

    resultat: dict[str, Any] = {
        "champ": champ,
        "nb_troncons": len(notes),
        "note_moyenne": round(sum(notes) / len(notes), 4),
        "nb_temoins": len(temoins),
        "nb_hors_portee": hors_portee,
        "nb_non_alluviaux": non_alluviaux,
        "temoins": sorted(temoins, key=lambda t: -t["rang"]),
    }
    if not temoins:
        return resultat

    rangs = [t["rang"] for t in temoins]
    rangs_tries = sorted(rangs)
    milieu = len(rangs_tries) // 2
    resultat.update({
        "rang_median": round(rangs_tries[milieu] if len(rangs_tries) % 2
                             else (rangs_tries[milieu - 1] + rangs_tries[milieu]) / 2, 4),
        "rang_moyen": round(sum(rangs) / len(rangs), 4),
        "part_decile_superieur": round(sum(1 for r in rangs if r >= 0.9) / len(rangs), 4),
        "part_quartile_superieur": round(sum(1 for r in rangs if r >= 0.75) / len(rangs), 4),
    })
    # Gain : combien de fois mieux que le hasard, qui placerait 10 % des
    # temoins dans le decile superieur.
    resultat["gain_decile"] = round(resultat["part_decile_superieur"] / 0.10, 2)
    resultat["gain_quartile"] = round(resultat["part_quartile_superieur"] / 0.25, 2)
    return resultat


def rendre(resultat: dict[str, Any]) -> str:
    """Compte rendu lisible, avec la reserve statistique qui s'impose."""
    lignes = [
        "",
        f"Evaluation du champ « {resultat['champ']} »",
        "-" * 62,
        f"  {resultat['nb_troncons']} troncons analyses, note moyenne {resultat['note_moyenne']}",
        f"  {resultat['nb_temoins']} temoin(s) alluvionnaire(s) rattache(s)",
    ]
    if resultat["nb_non_alluviaux"]:
        lignes.append(f"  {resultat['nb_non_alluviaux']} occurrence(s) aurifere(s) ecartee(s) : "
                      f"a plus de {DISTANCE_ALLUVIAL_M:.0f} m du lit, donc tenues pour")
        lignes.append("    filoniennes plutot qu'alluvionnaires")
    if resultat["nb_hors_portee"]:
        lignes.append(f"  {resultat['nb_hors_portee']} ecartee(s) : trop loin de tout troncon analyse")

    if not resultat["nb_temoins"]:
        lignes += ["", "  Aucun temoin exploitable : evaluation impossible.",
                   "  Elargissez l'emprise, ou verifiez que la nomenclature des gites",
                   "  distingue bien les travaux alluvionnaires (commande « sonder »)."]
        return "\n".join(lignes)

    lignes += [
        "",
        f"  Rang median des temoins    {resultat['rang_median']:.3f}   (0,5 = hasard)",
        f"  Part dans le decile sup.   {resultat['part_decile_superieur']:.0%}   "
        f"soit {resultat['gain_decile']}x le hasard",
        f"  Part dans le quartile sup. {resultat['part_quartile_superieur']:.0%}   "
        f"soit {resultat['gain_quartile']}x le hasard",
        "",
        "  Temoins, du mieux classe au moins bien :",
    ]
    for temoin in resultat["temoins"][:15]:
        lignes.append(f"    rang {temoin['rang']:.3f}  note {temoin['note']:.3f}  "
                      f"a {temoin['distance_m']:>3} m du lit  {temoin['nom']}")

    lignes += ["", "  " + "-" * 60]
    if resultat["nb_temoins"] < 10:
        lignes.append(f"  Reserve : {resultat['nb_temoins']} temoins ne fondent aucune conclusion")
        lignes.append("  statistique. Ce chiffre indique une tendance, rien de plus.")
    lignes.append("  Le tri alluvionnaire/filonien repose sur la distance au lit, faute de")
    lignes.append("  tables de correspondance publiees pour la nomenclature BRGM.")
    return "\n".join(lignes)
