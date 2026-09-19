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

import datetime
import json
import logging
from itertools import combinations
from pathlib import Path
from typing import Any

from . import export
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


# ---------------------------------------------------------------------------
# Validation d'une ponderation sur les fenetres deja calculees
# ---------------------------------------------------------------------------

class _Troncon:
    """Le minimum qu'attendent `rattacher` et `evaluer`."""
    __slots__ = ("geometry", "props", "metrics")

    def __init__(self, geometry, props, metrics):
        self.geometry, self.props, self.metrics = geometry, props, metrics


def _fenetre(dossier: Path, rang: int, groupe, cfg_projected: str):
    """Charge la fenetre d'un groupe et VERIFIE que c'est bien la sienne.

    Le rapprochement repose sur le numero de fichier, lui-meme issu de l'ordre
    des groupes. Un couplage par convention se rompt en silence : on compare
    donc l'emprise du fichier a celle que le groupe produit, et l'on refuse
    plutot que de valider un groupe contre la fenetre d'un autre.
    """
    from . import terrain
    from .geo import reproject
    from shapely.geometry import shape

    chemin = dossier / f"terrain-{rang:02d}.geojson"
    if not chemin.exists():
        return None, f"{chemin.name} absent"

    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    attendue = terrain.emprise(groupe)
    trouvee = (donnees.get("metadata") or {}).get("emprise")
    if not trouvee or max(abs(a - b) for a, b in zip(attendue, trouvee)) > 1e-6:
        return None, (f"{chemin.name} ne correspond pas a ce groupe "
                      "(emprise differente) : relancez « valider-terrain »")

    prep = preparer(donnees)
    troncons = []
    for feat, props, scores in prep["troncons"]:
        troncons.append((shape(feat["geometry"]), props, scores))
    return {"chemin": chemin, "poids": prep["poids"], "troncons": troncons,
            "irreproductibles": prep["irreproductibles"],
            "projete": [reproject(g, "EPSG:4326", cfg_projected) for g, _, _ in troncons]}, None


# Champs de CONTROLE : ils ne dependent d'aucun poids et ne servent pas a
# scorer, mais a eprouver une explication concurrente.
#
# Les temoins sont des sites d'orpaillage DE LOISIR. On y accede a pied, on y
# tient debout dans l'eau : ils sont donc biaises vers les troncons accessibles
# et a pente douce. Si le modele classe haut ces memes troncons, une partie de
# son succes pourrait ne rien devoir a l'or -- il predirait ou l'on prospecte,
# pas ou l'on trouve. Classer les temoins sur l'accessibilite seule, puis sur
# la pente seule, met ce soupcon a l'epreuve.
#
# Chaque champ est inverse pour que « plus grand » signifie toujours « plus
# favorable au temoin », comme pour le score : au plus pres d'une route, au
# plus plat. Une valeur absente vaut le pire cas.
CONTROLES = {
    "acces": ("acces_m", "proximite d'une voie d'acces"),
    "pente_locale": ("pente_locale", "faiblesse de la pente locale"),
}
_PIRE = -1e12


def _note_de_controle(props, champ: str) -> float:
    valeur = props.get(CONTROLES[champ][0])
    return _PIRE if valeur is None else -float(valeur)


# Appariement. Le rang brut compare un temoin a TOUS les troncons de sa
# fenetre, y compris aux gorges ou l'on ne descend pas et aux ruisseaux sans
# route. Or les temoins sont des sites d'orpaillage de loisir : ils sont
# accessibles et a pente douce par construction, et le controle l'a mesure --
# pente seule 0,828, acces seul 0,744, contre 0,761 pour le modele entier.
#
# Comparer un temoin aux seuls troncons AUSSI plats et AUSSI accessibles que lui
# retire ces deux explications concurrentes du calcul. Ce qui reste au-dessus de
# 0,5 est ce que le modele sait en propre.
CALIPER = 0.15          # ecart de rang tolere sur chaque variable d'appariement
MIN_PAIRS = 15          # en deca, le rang n'a plus de sens : le temoin est ecarte


def _rangs_internes(valeurs: list[float]) -> list[float]:
    """Rang moyen de chaque valeur dans sa propre liste, de 0 a 1."""
    n = len(valeurs)
    if not n:
        return []
    ordre = sorted(range(n), key=lambda i: valeurs[i])
    rangs = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j < n and valeurs[ordre[j]] == valeurs[ordre[i]]:
            j += 1
        moyen = ((i + j - 1) / 2.0) / max(n - 1, 1)
        for k in range(i, j):
            rangs[ordre[k]] = moyen
        i = j
    return rangs


def _inverse(props, cle, pire):
    valeur = props.get(cle)
    return pire if valeur is None else -float(valeur)


def _rangs_par_temoin(fenetres, groupes, poids, penalite, projected, champ, liste):
    for t in liste:
        t.segment, t.rang, t.note, t.echec = None, None, None, None
    retenus = evaluer_ponderation(fenetres, groupes, poids, penalite, projected, champ)
    return {id(t): t.rang for t in retenus}


def comparer_a(fenetres, groupes, poids, penalite, projected, liste,
               champ: str, reference: str) -> list:
    """Le modele bat-il une variable brute, temoin par temoin ?

    L'appariement -- ne comparer un temoin qu'aux troncons aussi plats et aussi
    accessibles que lui -- echoue precisement la ou il faudrait : un temoin
    situe a l'extreme des deux variables n'a aucun comparable, et se trouve
    ecarte. Or c'est le cas de beaucoup de sites de loisir, plats ET accessibles.

    La comparaison appariee du MEME temoin sous deux classements n'a pas ce
    defaut : chaque temoin fournit un ecart, aucun n'est perdu. La question
    devient « le modele classe-t-il ce temoin mieux que ne le ferait la pente
    seule ? », et la reponse se lit comme un test des signes.
    """
    du_modele = _rangs_par_temoin(fenetres, groupes, poids, penalite, projected,
                                  champ, liste)
    de_la_reference = _rangs_par_temoin(fenetres, groupes, poids, penalite, projected,
                                        reference, liste)
    ecarts = []
    for t in liste:
        a, b = du_modele.get(id(t)), de_la_reference.get(id(t))
        if a is not None and b is not None:
            ecarts.append((t, a - b))
    return ecarts


def _table_comparaison(ecarts, champ: str, reference: str) -> list[str]:
    from . import terrain

    if not ecarts:
        return ["  Aucun temoin classe sous les deux angles : comparaison impossible."]

    par_riviere: dict[str, list[float]] = {}
    regions: dict[str, str] = {}
    for temoin, ecart in ecarts:
        par_riviere.setdefault(temoin.cle_cours_d_eau, []).append(ecart)
        regions.setdefault(temoin.cle_cours_d_eau, terrain.region(temoin.departement))
    medianes = {c: terrain._mediane(v) for c, v in par_riviere.items()}

    par_region: dict[str, list[float]] = {}
    for cle, valeur in medianes.items():
        par_region.setdefault(regions[cle], []).append(valeur)
    med_reg = {r: terrain._mediane(v) for r, v in par_region.items()}

    gagne_riv = sum(1 for v in medianes.values() if v > 0)
    gagne_reg = sum(1 for v in med_reg.values() if v > 0)
    lignes = ["", "=" * terrain.LARGEUR,
              f"LE MODELE CONTRE « {reference} » SEUL".center(terrain.LARGEUR),
              "=" * terrain.LARGEUR, "",
              "  Chaque temoin est classe deux fois : par le modele entier, puis par",
              f"  la seule variable « {reference} ». L'ecart dit ce que les dix autres",
              "  criteres apportent -- ou coutent. Un ecart NEGATIF signifie que la",
              "  variable brute, seule, classe le temoin mieux que le modele.", "",
              f"  {len(ecarts)} temoin(s), {len(medianes)} cours d'eau, {len(med_reg)} region(s)",
              "",
              f"  Ecart median par temoin        {terrain._mediane([e for _, e in ecarts]):+.3f}",
              f"  Ecart median par cours d'eau   {terrain._mediane(list(medianes.values())):+.3f}"
              "   <- le chiffre qui compte",
              f"  Ecart median par region        {terrain._mediane(list(med_reg.values())):+.3f}",
              "",
              f"  Le modele l'emporte sur   {gagne_riv}/{len(medianes)} cours d'eau   "
              f"p = {terrain.binomiale_sup(gagne_riv, len(medianes)):.4f}",
              f"                            {gagne_reg}/{len(med_reg)} region(s)   "
              f"p = {terrain.binomiale_sup(gagne_reg, len(med_reg)):.4f}",
              "", "  Par region :",
              f"    {'region':<18}{'rivieres':>9}{'ecart median':>15}"]
    for nom, valeur in sorted(med_reg.items(), key=lambda kv: -kv[1]):
        marque = "+" if valeur > 0 else "-"
        lignes.append(f"  {marque} {nom:<18}{len(par_region[nom]):>9}{valeur:>+15.3f}")
    return lignes


def evaluer_apparie(groupe, segments, props_par_segment, champ: str,
                    caliper: float = CALIPER, min_pairs: int = MIN_PAIRS) -> int:
    """Classe chaque temoin parmi ses seuls comparables. Rend le nombre d'ecartes."""
    from . import temoins as tm

    notes = [s.metrics.get(champ) or 0.0 for s in segments]
    plat = _rangs_internes([_inverse(p, "pente_locale", -1e9) for p in props_par_segment])
    proche = _rangs_internes([_inverse(p, "acces_m", -1e12) for p in props_par_segment])
    position = {id(s): i for i, s in enumerate(segments)}

    ecartes = 0
    for temoin in groupe:
        if temoin.segment is None:
            continue
        i = position.get(id(temoin.segment))
        if i is None:
            continue
        pairs = [j for j in range(len(segments))
                 if abs(plat[j] - plat[i]) <= caliper
                 and abs(proche[j] - proche[i]) <= caliper]
        if len(pairs) < min_pairs:
            temoin.rang, temoin.note = None, None
            ecartes += 1
            continue
        temoin.note = notes[i]
        temoin.rang = tm._percentile(notes[i], [notes[j] for j in pairs])
    return ecartes


def evaluer_ponderation(fenetres, groupes, poids, penalite: float,
                        projected: str, champ: str = "score",
                        apparie: bool = False):
    """Rang de chaque temoin sous une ponderation donnee."""
    from . import temoins as tm

    retenus, ecartes = [], 0
    for fenetre, groupe in zip(fenetres, groupes):
        if fenetre is None:
            continue
        segments = []
        for geom_proj, (_, props, scores) in zip(fenetre["projete"], fenetre["troncons"]):
            if champ in CONTROLES:
                note = _note_de_controle(props, champ)
            elif champ == "score":
                note = rejouer(props, scores, poids, penalite)
            else:
                note = model.facteurs(scores, poids).get(champ)
            # « cours d'eau sans nom » est une etiquette d'affichage, pas un nom.
            # La relire telle quelle empechait le repli par la distance, reserve
            # aux troncons anonymes.
            if props.get("nom") == export.SANS_NOM:
                props = {**props, "nom": None}
            segments.append(_Troncon(geom_proj, props, {champ: note}))
        tm.rattacher(groupe, segments, projected)
        tm.evaluer(groupe, segments, champ=champ)
        if apparie:
            ecartes += evaluer_apparie(groupe, segments,
                                       [s.props for s in segments], champ)
        retenus.extend(t for t in groupe if t.rang is not None)
    return (retenus, ecartes) if apparie else retenus


def executer(cfg, dossier_fenetres, chemin_sortie, variantes,
             champ: str = "score", fichier_temoins=None,
             ablation: bool = False, apparie: bool = False,
             contre: str | None = None) -> Path:
    """Compare des ponderations sur les fenetres deja calculees.

    Aucun reseau, aucun recalcul de sous-score : quelques secondes la ou une
    passe complete demande pres de deux heures. C'est ce qui rend possible de
    tester une hypothese, de la voir echouer, et d'en tester une autre dans la
    meme minute.
    """
    from . import terrain, temoins as tm, version_du_code

    dossier = Path(dossier_fenetres)
    projected = cfg.get("crs.projected", "EPSG:2154")
    penalite = float(cfg.get("scoring.penalite_lit_stagnant", 0.15))

    liste = tm.charger(fichier_temoins)
    if any(t.lon is None for t in liste):
        tm.geocoder(liste)
    groupes = terrain.grouper(liste)
    groupes.sort(key=len, reverse=True)

    lignes = ["=" * terrain.LARGEUR, "REJEU DE PONDERATION".center(terrain.LARGEUR),
              "=" * terrain.LARGEUR,
              f"  code {version_du_code()}   "
              f"rejeu du {datetime.datetime.now():%d/%m/%Y a %Hh%M}", "",
              "Les sous-scores ne dependent pas des poids : on les relit dans les",
              "fenetres deja calculees au lieu de tout recommencer. Rien n'est",
              f"interroge sur le reseau. Champ evalue : « {champ} ».", ""]

    fenetres, soucis = [], []
    for rang, groupe in enumerate(groupes, 1):
        fenetre, souci = _fenetre(dossier, rang, groupe, projected)
        fenetres.append(fenetre)
        if souci:
            soucis.append(souci)
    utilisables = sum(1 for f in fenetres if f)
    irreproductibles = sum(f["irreproductibles"] for f in fenetres if f)

    lignes.append(f"  {utilisables}/{len(groupes)} fenetre(s) relues dans {dossier}"
                  + (f", {irreproductibles} troncon(s) irreproductible(s)"
                     if irreproductibles else ""))
    for souci in soucis[:6]:
        lignes.append(f"      [ignoree] {souci}")
    if not utilisables:
        lignes += ["", "  Rien a rejouer. Lancez d'abord « valider-terrain », qui",
                   "  depose les fenetres dans front/data/terrain/."]
        Path(chemin_sortie).write_text("\n".join(lignes) + "\n", encoding="utf-8")
        return Path(chemin_sortie)

    derniers_ecartes = [0]

    def mesurer(poids):
        for t in liste:
            t.segment, t.rang, t.note, t.echec = None, None, None, None
        sortie = evaluer_ponderation(fenetres, groupes, poids, penalite, projected,
                                     champ, apparie=apparie)
        retenus, derniers_ecartes[0] = sortie if apparie else (sortie, 0)
        return retenus, terrain.statistiques(retenus)

    if contre:
        ecarts = comparer_a(fenetres, groupes, dict(cfg.weights), penalite, projected,
                            liste, champ, contre)
        lignes += _table_comparaison(ecarts, champ, contre)
        lignes += ["", "  " + "-" * (terrain.LARGEUR - 4),
                   "  ATTENTION AUX ESSAIS REPETES. Chaque ponderation essayee est un",
                   "  degre de liberte depense : en tester vingt et retenir la meilleure",
                   "  produit un p attendu autour de 1/20 par le seul hasard."]
        chemin = Path(chemin_sortie)
        chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
        return chemin

    if apparie:
        lignes += ["", "  APPARIE : chaque temoin n'est plus compare a toute sa fenetre,",
                   "  mais aux seuls troncons AUSSI plats et AUSSI accessibles que lui",
                   f"  (ecart de rang <= {CALIPER:.2f} sur chacune des deux variables,",
                   f"  au moins {MIN_PAIRS} comparables, sinon le temoin est ecarte).",
                   "",
                   "  Les temoins sont des sites d'orpaillage DE LOISIR, donc plats et",
                   "  accessibles par construction : pente seule 0,828 et acces seul",
                   "  0,744, contre 0,761 pour le modele entier. Retirer ces deux",
                   "  explications du calcul laisse voir ce que le modele sait en propre.",
                   "  Un rang qui retombe a 0,5 signifie qu'il ne savait rien d'autre.", ""]

    if champ in CONTROLES:
        ablation = False
        variantes = [(f"CONTROLE : {CONTROLES[champ][1].upper()}", dict(cfg.weights))]
        lignes += ["", "  Champ de CONTROLE : il ne depend d'aucun poids. On ne mesure",
                   "  pas ici la qualite du modele, mais si les temoins se trouvent",
                   "  deja, par eux-memes, dans les troncons que ce champ favorise.",
                   "  Un rang median tres au-dessus de 0,5 designe une explication",
                   "  concurrente au succes du modele.", ""]

    if ablation:
        lignes += _table_ablation(cfg, mesurer)
    else:
        for nom, poids in variantes:
            retenus, _ = mesurer(poids)
            lignes += ["", "=" * terrain.LARGEUR, nom.center(terrain.LARGEUR),
                       "=" * terrain.LARGEUR, ""]
            if apparie and derniers_ecartes[0]:
                lignes += [f"  {derniers_ecartes[0]} temoin(s) ecarte(s) faute de "
                           f"{MIN_PAIRS} comparables dans leur fenetre.", ""]
            lignes += terrain._rendre(retenus, 0)

    lignes += ["", "  " + "-" * (terrain.LARGEUR - 4),
               "  ATTENTION AUX ESSAIS REPETES. Chaque ponderation essayee est un",
               "  degre de liberte depense : en tester vingt et retenir la meilleure",
               "  produit un p attendu autour de 1/20 par le seul hasard. Le p",
               "  affiche ci-dessus ne vaut que pour UNE hypothese posee d'avance.",
               "  Notez ce que vous essayez, et divisez votre seuil par le nombre",
               "  d'essais."]
    chemin = Path(chemin_sortie)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin


def _fraction(st) -> str:
    return f"{st['sup_regions']}/{len(st['medianes_regions'])}"


def _table_ablation(cfg, mesurer) -> list[str]:
    """Retire chaque critere a son tour, et mesure ce qu'on y perd.

    Ce n'est PAS du reglage : on ne retient pas le meilleur, on attribue. La
    question posee est « quel indice porte le signal », et la reponse oriente
    l'investissement -- si l'arsenic mesure porte tout, la suite est d'autres
    traceurs geochimiques ; si ce sont les gites deduits, la suite est un
    meilleur inventaire.

    Chaque ligne repond a sa propre question, ce qui n'est pas la meme chose
    que d'essayer vingt ponderations pour garder la plus flatteuse. La reserve
    sur les essais repetes vaut quand meme : elle est rappelee dessous.
    """
    from . import terrain

    reference = dict(cfg.weights)
    _, base = mesurer(reference)
    if base["mediane_riviere"] is None:
        return ["  Aucun temoin rattache : rien a ablater."]

    lignes = ["", "=" * terrain.LARGEUR,
              "ABLATION : CE QUE CHAQUE CRITERE APPORTE".center(terrain.LARGEUR),
              "=" * terrain.LARGEUR, "",
              "Chaque critere est mis a zero tour a tour. La colonne « delta » dit",
              "ce qu'on perd en le retirant : un critere dont le retrait ne change",
              "rien n'apporte rien.", "",
              f"    {'critere retire':<24}{'rivieres':>9}{'mediane':>9}{'delta':>8}"
              f"{'regions':>9}{'p region':>10}",
              f"    {'-' * 67}",
              f"    {'(reference)':<24}{len(base['medianes_rivieres']):>9}"
              f"{base['mediane_riviere']:>9.3f}{'—':>8}"
              f"{_fraction(base):>9}{base['p_regions']:>10.4f}"]

    resultats = []
    for cle in model.CRITERIA:
        if cfg.weights.get(cle, 0.0) <= 0:
            continue
        _, st = mesurer({**reference, cle: 0.0})
        if st["mediane_riviere"] is None:
            continue
        resultats.append((cle, st, st["mediane_riviere"] - base["mediane_riviere"]))

    # Du plus couteux a retirer au moins couteux : ce qui porte le signal en tete.
    for cle, st, delta in sorted(resultats, key=lambda r: r[2]):
        lignes.append(
            f"    {cle[:24]:<24}{len(st['medianes_rivieres']):>9}"
            f"{st['mediane_riviere']:>9.3f}{delta:>+8.3f}"
            f"{_fraction(st):>9}{st['p_regions']:>10.4f}")

    lignes += ["",
               "  Un delta NEGATIF signifie que retirer le critere degrade : il",
               "  portait donc du signal. Un delta nul ou positif signifie qu'il",
               "  n'apportait rien, ou nuisait.", "",
               "  Rappel d'echelle : les temoins jugent QUELLE RIVIERE, pas ou sur",
               "  la riviere. Les criteres de piegeage ne peuvent donc pas etre",
               "  departages ici, et leur delta proche de zero ne les disculpe ni",
               "  ne les accuse -- il dit seulement que ce test ne les voit pas."]
    return lignes
