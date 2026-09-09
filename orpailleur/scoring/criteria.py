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
EXPOSANT_HAWKES = 1.0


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


def upstream_source_score(contributions: list[tuple[str, float]], scale_m: float,
                          bassin_local_m: float | None = None,
                          exposant_dilution: float = 0.5) -> float:
    """Presence d'une source primaire potentielle dans le bassin amont.

    `contributions` liste les (classe d'indice, distance amont en m) des
    troncons draines. On retient la meilleure contribution ponderee par la
    distance : l'or alluvionnaire se concentre surtout dans les premiers
    kilometres sous sa source, puis se disperse et s'affine.
    """
    if not contributions:
        return 0.0
    # Hierarchie explicite des indices. Une mine ou un gite aurifere recense
    # prime sur toute lecture lithologique : le premier constate une
    # mineralisation, la seconde ne fait que la rendre plausible. Une mine
    # prouve en outre que le filon affleurait, donc qu'il a nourri l'erosion.
    # Une occurrence non aurifere compte quand meme : les districts
    # metalliferes associent souvent plusieurs substances.
    weights = {
        "mine_or": 1.0,
        "gite_or": 0.95,
        "source_forte": 0.80,
        "mine_autre": 0.50,
        "source_moderee": 0.45,
        "gite_autre": 0.40,
        "placer": 0.15,
    }
    best = 0.0
    for contribution in contributions:
        klass, distance = contribution[0], contribution[1]
        base = weights.get(klass, 0.0)
        if base <= 0:
            continue
        note = base * _decay(distance, scale_m)
        # Bassin draine au point ou la source alimente le reseau, quand il est
        # connu : sans lui on ne module pas plutot que de deviner.
        bassin_source = contribution[2] if len(contribution) > 2 else None
        if bassin_source is not None and bassin_local_m:
            note *= dilution(bassin_source, bassin_local_m, exposant_dilution)
        best = max(best, note)
    return round(min(1.0, best), 4)


def meilleure_contribution(contributions, scale_m: float):
    """Contribution qui porte le score, pour pouvoir la nommer a l'utilisateur.

    Repose sur la meme ponderation que upstream_source_score : ce qui est
    affiche est bien ce qui a compte.
    """
    weights = {
        "mine_or": 1.0, "gite_or": 0.95, "source_forte": 0.80,
        "mine_autre": 0.50, "source_moderee": 0.45, "gite_autre": 0.40,
        "placer": 0.15,
    }
    meilleure, valeur = None, 0.0
    for contribution in contributions:
        klass, distance = contribution[0], contribution[1]
        note = weights.get(klass, 0.0) * _decay(distance, scale_m)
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
