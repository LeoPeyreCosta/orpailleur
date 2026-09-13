"""Criteres elementaires, chacun normalise dans [0, 1].

Chaque fonction repond a une question de terrain precise, et reste
volontairement independante des autres : c'est ce qui permet a la carte de
rejouer la ponderation cote client et d'expliquer chaque cible.
"""

from __future__ import annotations

import math


def _decay(distance_m: float | None, scale_m: float) -> float:
    """Decroissance exponentielle bornee, 1 au contact, ~0.37 a l'echelle donnee."""
    if distance_m is None or distance_m < 0 or scale_m <= 0:
        return 0.0
    return math.exp(-distance_m / scale_m)


def attenuation(distance_m: float | None, portee_m: float) -> float:
    """Decroissance exponentielle bornee : 1 au contact, ~0.37 a la portee.

    Exposee pour que les etapes du pipeline qui propagent un indice le long du
    reseau attenuent exactement comme les criteres, et non a leur facon.
    """
    return _decay(distance_m, portee_m)


def confluence_score(distance_m: float | None, tributary_ratio: float, scale_m: float,
                     affluent_aurifere: bool | None = None) -> float:
    """Proximite en aval d'une confluence.

    Deux courants qui se rencontrent creent une zone de turbulence puis de
    ralentissement. L'effet ne vaut que si l'affluent pese reellement : un
    ruisselet sur un drain principal ne perturbe rien.

    La taille ne fait pourtant pas tout, et joue meme dans les deux sens. Un
    affluent qui draine une mineralisation apporte de l'or au point de
    rencontre ; un gros affluent sterile apporte surtout du sterile, et dilue
    la teneur du drain principal dans un volume accru de sediments. On module
    donc selon ce que l'affluent draine, quand la geologie permet de le savoir.
    """
    proximity = _decay(distance_m, scale_m)
    # Un affluent apportant 10 % du drain principal compte deja pour moitie.
    weight = min(1.0, math.sqrt(max(0.0, min(1.0, tributary_ratio)) / 0.1)) if tributary_ratio > 0 else 0.0

    if affluent_aurifere is True:
        apport = 1.0
    elif affluent_aurifere is False:
        apport = 0.45   # la confluence piege toujours, mais l'apport est sterile
    else:
        apport = 0.8    # geologie inconnue : ni credit ni penalite marquee
    return round(proximity * weight * apport, 4)


def fault_proximity_score(distance_m: float | None, scale_m: float) -> float:
    """Proximite d'un accident tectonique.

    Les filons de quartz aurifers se mettent en place dans les zones de
    fracturation : un cours d'eau qui recoupe un accident peut en eroder
    directement la mineralisation.
    """
    return round(_decay(distance_m, scale_m), 4)


def placer_host_score(classes: list[str]) -> float:
    """Le lit repose-t-il sur un materiau de placer ?"""
    if not classes:
        return 0.0
    if "placer" in classes:
        # Alluvions au contact d'un socle : configuration ideale, le bedrock
        # est proche et l'or n'a pas des metres de steriles au-dessus de lui.
        if any(c in ("source_forte", "source_moderee") for c in classes):
            return 1.0
        return 0.7
    if "defavorable" in classes and not any(c.startswith("source") for c in classes):
        return 0.0
    return 0.25


# Exposant de l'equation de dilution. La valeur 1 correspond a l'equation de
# Hawkes (1976), standard de la geochimie d'exploration :
#
#     Cm.Am = Aa.(Ca - Cb) + Cb.Am     d'ou     Cm - Cb = (Aa/Am).(Ca - Cb)
#
# soit une anomalie au-dessus du fond proportionnelle au rapport des surfaces
# drainees. Cette formulation vaut pour un element qui se melange au sediment.
# Des travaux ulterieurs l'ont generalisee en introduisant des coefficients
# rendant compte du comportement contraste des differents elements ; c'est
# precisement le cas de l'or, charge de fond dense qui retarde sur le sediment
# leger et se concentre dans le lit au lieu de se diluer comme un traceur
# passif. On l'amortit donc, sans mesure a l'appui : voir REFERENCES.md.
#
# L'equation suppose une anomalie *ponctuelle*, diluee dans le sterile qui
# l'entoure : voir CLASSES_ETENDUES plus bas, qui en delimite le domaine.


def dilution(bassin_source_m: float, bassin_local_m: float, exposant: float = 0.5) -> float:
    """Attenuation de l'anomalie par dilution dans le sediment sterile.

    L'or ne disparait pas en voyageant : les pertes de masse par abrasion sont
    de l'ordre de 0,01 a 0,1 % par kilometre, negligeables a l'echelle d'un
    bassin. Ce qui fait chuter la teneur vers l'aval est le volume croissant de
    sediment sterile dans lequel une quantite inchangee se repartit. La bonne
    variable n'est donc pas la distance parcourue mais le rapport des bassins
    draines -- c'est la structure meme de l'equation de Hawkes.

    `exposant` vaut 1 pour la dilution stricte de Hawkes, 0 pour l'ignorer.
    La valeur par defaut traduit le comportement particulier de l'or.
    """
    if bassin_local_m <= 0 or bassin_source_m <= 0:
        return 1.0
    return min(1.0, (bassin_source_m / bassin_local_m) ** exposant)


# --------------------------------------------------------------------------- #
# Hierarchie des indices amont
# --------------------------------------------------------------------------- #

# Une mine ou un gite aurifere recense prime sur toute lecture lithologique : le
# premier constate une mineralisation, la seconde ne fait que la rendre
# plausible. Une mine prouve en outre que le filon affleurait, donc qu'il a
# nourri l'erosion. Une occurrence non aurifere compte quand meme : les
# districts metalliferes associent souvent plusieurs substances.
POIDS_INDICE: dict[str, float] = {
    "mine_or": 1.0,
    "gite_or": 0.95,
    "source_forte": 0.80,
    "mine_autre": 0.50,
    "source_moderee": 0.45,
    "gite_autre": 0.40,
    "placer": 0.15,
}

# Indices etendus, par opposition aux indices ponctuels. L'equation de Hawkes
# dilue une anomalie *ponctuelle* dans le sediment sterile qui l'entoure : un
# filon livre une quantite fixe d'or, qui se repartit dans un volume croissant.
# Une lithologie n'est pas un point. Quand tout le bassin amont est granitique,
# il n'y a pas de sterile ou se diluer, et le rapport des bassins ne mesure plus
# rien. Diluer la lithologie comme un filon ecrasait mecaniquement tout indice
# lithologique sur un cours d'eau un peu grand -- c'est-a-dire precisement la ou
# l'orpaillage se pratique.
CLASSES_ETENDUES = {"source_forte", "source_moderee", "placer"}

# Indices lus sur la carte regionale au-dela du reseau hydrographique acquis.
# La direction d'arrivee d'un cours d'eau dit de quel socle il descend, mais on
# ignore quelle part de son bassin ce socle represente : l'indice est reel, sa
# portee est incertaine, d'ou une decote.
CREDIT_CONTEXTE = 0.55
PREFIXE_CONTEXTE = "contexte_"

POIDS_INDICE.update({
    PREFIXE_CONTEXTE + classe: round(poids * CREDIT_CONTEXTE, 3)
    for classe, poids in list(POIDS_INDICE.items())
})

# Aucun indice de contexte n'est dilue, pas meme un gite ponctuel : on ne
# connait pas le bassin qu'il alimente, puisque c'est justement le bassin qu'on
# n'a pas acquis. Appliquer par-dessus la decote une dilution calculee sur un
# bassin tronque reviendrait a compter deux fois la meme incertitude, et dans
# une direction qu'on ne maitrise pas. La decote la porte seule.
CLASSES_ETENDUES |= {classe for classe in POIDS_INDICE
                     if classe.startswith(PREFIXE_CONTEXTE)}


def _note_indice(contribution, scale_m: float, bassin_local_m: float | None,
                 exposant_dilution: float) -> float:
    """Note d'un indice amont : poids de sa classe, attenue par la distance
    parcourue puis, s'il est ponctuel, par la dilution.

    `contribution` est un tuple (classe, distance_m, bassin_draine_m, libelle) ;
    seuls les trois premiers champs comptent ici.
    """
    klass, distance = contribution[0], contribution[1]
    base = POIDS_INDICE.get(klass, 0.0)
    if base <= 0:
        return 0.0
    note = base * _decay(distance, scale_m)
    bassin_source = contribution[2] if len(contribution) > 2 else None
    if klass not in CLASSES_ETENDUES and bassin_source is not None and bassin_local_m:
        note *= dilution(bassin_source, bassin_local_m, exposant_dilution)
    return note


def upstream_source_score(contributions, scale_m: float,
                          bassin_local_m: float | None = None,
                          exposant_dilution: float = 0.5) -> float:
    """Presence d'une source primaire potentielle dans le bassin amont.

    `contributions` liste les indices draines sous la forme
    (classe, distance amont en m, bassin draine en m, libelle). On retient la
    meilleure contribution ponderee : l'or alluvionnaire se concentre surtout
    dans les premiers kilometres sous sa source, puis se disperse et s'affine.
    """
    if not contributions:
        return 0.0
    best = max(_note_indice(c, scale_m, bassin_local_m, exposant_dilution)
               for c in contributions)
    return round(min(1.0, best), 4)


def meilleure_contribution(contributions, scale_m: float,
                           bassin_local_m: float | None = None,
                           exposant_dilution: float = 0.5):
    """Contribution qui porte le score, pour pouvoir la nommer a l'utilisateur.

    Repose sur la meme notation que upstream_source_score : ce qui est affiche
    est bien ce qui a compte.
    """
    meilleure, valeur = None, 0.0
    for contribution in contributions:
        note = _note_indice(contribution, scale_m, bassin_local_m, exposant_dilution)
        if note > valeur:
            meilleure, valeur = contribution, note
    return meilleure


def width_expansion_score(local_width: float | None, upstream_width: float | None) -> float:
    """Elargissement du lit apres un etranglement.

    Un resserrement accelere le courant, l'elargissement qui suit le freine
    brutalement : la charge lourde tombe des l'entree de la zone large.
    """
    if not local_width or not upstream_width or upstream_width <= 0:
        return 0.0
    ratio = local_width / upstream_width
    if ratio <= 1.05:
        return 0.0
    # Un doublement de largeur sature le critere.
    return round(min(1.0, (ratio - 1.05) / 0.95), 4)
