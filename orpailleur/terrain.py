"""Validation sur le terrain : le modele classe-t-il haut ce qu'on orpaille ?

Le raisonnement etait a l'envers. On choisissait des emprises pour d'autres
raisons -- une riviere reputee, une zone stérile temoin -- puis on regardait
quels temoins s'y trouvaient. Sur l'emprise du Salat, trois sur quarante-huit.
Trois points sur une meme riviere ne sont pas trois observations : ils
partagent la meme geologie amont, le meme polygone lithologique, les memes
gites voisins.

On derive donc les emprises DES TEMOINS. Chaque groupe de temoins voisins
definit une fenetre, on analyse chaque fenetre, et l'on cumule les rangs. La
statistique cesse d'etre une tendance des lors qu'on a plusieurs dizaines de
points sur une quinzaine de cours d'eau independants.

Deux chiffres sont rapportes, et le second compte davantage :

  rang median par TEMOIN        flatte, parce que les temoins se groupent par
                                riviere et qu'une riviere bien classee en
                                apporte plusieurs d'un coup ;
  rang median par COURS D'EAU   une voix par riviere, ce qui corrige
                                l'autocorrelation spatiale.
"""

from __future__ import annotations

import datetime
import logging
import math
import textwrap
import time
import traceback
from pathlib import Path
from typing import Any

from shapely.geometry import MultiPoint, Point

from . import export, pipeline, temoins as tm, version_du_code
from .geo import bbox_to, transformer

log = logging.getLogger(__name__)

LARGEUR = 78

# Distance en deca de laquelle deux temoins sont analyses dans la meme fenetre.
# Assez large pour regrouper les temoins d'une meme riviere -- Crampagna,
# Varilhes, Benagues et Pamiers s'egrenent sur vingt kilometres d'Ariege --
# assez serre pour ne pas fabriquer des fenetres impossibles a calculer.
RAYON_GROUPE_M = 10_000.0

# Marge autour du groupe. Le centroide d'une commune n'est pas sur la riviere,
# mais la riviere traverse en general la commune : quatre kilometres suffisent
# a la faire entrer dans la fenetre, et chaque kilometre de marge coute du
# calcul sur les quatre cotes a la fois.
MARGE_M = 4_000.0

# Cote maximal d'un groupe. Un groupe plus etale est SCINDE, jamais recadre :
# recadrer sur le milieu laisserait les temoins des bords hors de la fenetre,
# et ils disparaitraient du compte sans que rien ne le signale.
COTE_MAX_M = 16_000.0


def grouper(liste: list[tm.Temoin], rayon_m: float = RAYON_GROUPE_M,
            projected: str = "EPSG:2154") -> list[list[tm.Temoin]]:
    """Regroupe les temoins voisins, par simple lien.

    Deux temoins distants de moins de `rayon_m` tombent dans le meme groupe, et
    la relation se propage : c'est ce qui suit une riviere de commune en
    commune sans exiger que ses deux extremites soient proches.
    """
    situes = [t for t in liste if t.lon is not None and t.lat is not None]
    if not situes:
        return []

    tr = transformer("EPSG:4326", projected)
    points = [Point(*tr.transform(t.lon, t.lat)) for t in situes]

    groupes: list[list[int]] = []
    for i in range(len(situes)):
        voisins = [g for g in groupes
                   if any(points[i].distance(points[j]) <= rayon_m for j in g)]
        if not voisins:
            groupes.append([i])
            continue
        # Fusionner tous les groupes que ce temoin relie entre eux.
        fusion = [i]
        for g in voisins:
            fusion.extend(g)
            groupes.remove(g)
        groupes.append(fusion)

    sortie: list[list[tm.Temoin]] = []
    for g in groupes:
        sortie.extend(_scinder([situes[i] for i in sorted(g)], points, g))
    return sortie


def _scinder(groupe, points, indices, cote_max: float = COTE_MAX_M):
    """Coupe un groupe trop etale en morceaux qui tiennent dans une fenetre.

    Couper, et non recadrer : une fenetre centree sur le milieu d'un groupe
    trop long laisserait dehors les temoins des extremites, qui manqueraient au
    compte sans que rien ne le dise.
    """
    coords = [(points[i].x, points[i].y) for i in indices]
    largeur = max(x for x, _ in coords) - min(x for x, _ in coords)
    hauteur = max(y for _, y in coords) - min(y for _, y in coords)
    if max(largeur, hauteur) <= cote_max or len(groupe) < 2:
        return [groupe]

    axe = 0 if largeur >= hauteur else 1
    ordre = sorted(range(len(groupe)), key=lambda k: coords[k][axe])
    milieu = len(ordre) // 2
    gauche, droite = ordre[:milieu], ordre[milieu:]
    return (_scinder([groupe[k] for k in gauche], points,
                     [indices[k] for k in gauche], cote_max)
            + _scinder([groupe[k] for k in droite], points,
                       [indices[k] for k in droite], cote_max))


def emprise(groupe: list[tm.Temoin], marge_m: float = MARGE_M,
            projected: str = "EPSG:2154") -> tuple[float, float, float, float]:
    """Fenetre d'analyse autour d'un groupe, en WGS84."""
    tr = transformer("EPSG:4326", projected)
    enveloppe = MultiPoint([Point(*tr.transform(t.lon, t.lat)) for t in groupe]).bounds
    minx, miny, maxx, maxy = enveloppe
    large = (minx - marge_m, miny - marge_m, maxx + marge_m, maxy + marge_m)
    return bbox_to(large, projected, "EPSG:4326")


# Regroupement regional des temoins, par departement.
#
# Deux rivieres d'un meme massif ne sont pas deux observations independantes :
# elles partagent la geologie amont, les memes gites recenses, le meme fond
# geochimique. Les compter separement surestime la portee du resultat. La
# lecture par region est la plus severe des deux, et c'est celle qui doit
# tenir : sur la passe de septembre, 24 cours d'eau sur 31 au-dessus du hasard
# donnaient p = 0,0017, mais 7 regions sur 8 donnaient p = 0,035 -- significatif
# tout de meme, et c'est ce dernier chiffre qu'il faut citer.
REGIONS = {
    "09": "Pyrenees", "31": "Pyrenees", "65": "Pyrenees", "66": "Pyrenees",
    "11": "Pyrenees",
    "30": "Cevennes", "48": "Cevennes", "07": "Cevennes", "34": "Cevennes",
    "87": "Limousin", "19": "Limousin", "23": "Limousin", "24": "Limousin",
    "15": "Massif central", "63": "Massif central", "43": "Massif central",
    "03": "Massif central", "42": "Massif central", "12": "Massif central",
    "22": "Armorique", "56": "Armorique", "29": "Armorique", "35": "Armorique",
    "44": "Armorique", "53": "Armorique",
    "73": "Alpes", "74": "Alpes", "38": "Alpes", "05": "Alpes", "04": "Alpes",
    "25": "Jura", "39": "Jura", "70": "Jura", "90": "Jura", "01": "Jura",
    "67": "Vosges", "68": "Vosges", "88": "Vosges", "54": "Vosges", "57": "Vosges",
}


def region(departement: str) -> str:
    return REGIONS.get((departement or "").strip().zfill(2), "autre")


def binomiale_sup(k: int, n: int) -> float:
    """P(X >= k) pour n tirages a pile ou face. Le test des signes.

    Sous l'hypothese nulle -- le modele ne sait rien -- le rang d'un temoin est
    uniforme, d'esperance exactement 0,5 : la convention des rangs moyens le
    garantit meme en presence d'ex aequo. Compter combien de cours d'eau
    depassent 0,5 est donc un test exact, sans hypothese de distribution.
    """
    if n <= 0:
        return 1.0
    return sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n


def _mediane(valeurs: list[float]) -> float:
    tries = sorted(valeurs)
    milieu = len(tries) // 2
    if len(tries) % 2:
        return tries[milieu]
    return (tries[milieu - 1] + tries[milieu]) / 2.0


def executer(cfg, chemin: str | Path, dossier_sorties: str | Path,
             champ: str = "score", limite: int | None = None,
             fichier_temoins: str | Path | None = None) -> Path:
    """Analyse une fenetre par groupe de temoins, puis cumule les rangs."""
    dossier = Path(dossier_sorties)
    dossier.mkdir(parents=True, exist_ok=True)

    liste = tm.charger(fichier_temoins)
    manquants = sum(1 for t in liste if t.lon is None or t.lat is None)
    if manquants:
        log.info("Geocodage de %d temoin(s) a la commune...", manquants)
        tm.geocoder(liste)

    groupes = grouper(liste)
    groupes.sort(key=len, reverse=True)
    if limite:
        groupes = groupes[:limite]

    lignes = ["=" * LARGEUR, "VALIDATION SUR LE TERRAIN".center(LARGEUR), "=" * LARGEUR,
              f"  code {version_du_code()}   "
              f"passage du {datetime.datetime.now():%d/%m/%Y a %Hh%M}",
              "",
              "Les emprises sont derivees des temoins, et non l'inverse : chaque",
              "groupe de temoins voisins definit une fenetre, et les rangs se",
              f"cumulent. Champ evalue : « {champ} ».", ""]

    chemin = Path(chemin)
    retenus: list[tm.Temoin] = []
    echecs = 0
    faites = 0

    def _ecrire(interrompu: bool = False) -> None:
        """Depose sur le disque le rapport de ce qui est deja analyse.

        Appele apres CHAQUE fenetre. Une passe complete sur la cinquantaine de
        temoins demande des heures, dont l'essentiel a attendre des services
        publics : un rapport qui ne s'ecrirait qu'a la derniere ligne serait un
        rapport qu'une coupure de reseau, une mise en veille ou un Ctrl-C fait
        disparaitre en entier, fenetres deja calculees comprises.
        """
        fin = ["", "=" * LARGEUR, "RESULTAT".center(LARGEUR), "=" * LARGEUR, ""]
        if faites < len(groupes):
            fin += [f"  {'Passage interrompu' if interrompu else 'Passage en cours'} : "
                    f"{faites} fenetre(s) analysee(s) sur {len(groupes)}.",
                    "  Resultat PARTIEL.", ""]
        fin += _rendre(retenus, echecs)
        chemin.write_text("\n".join(lignes + fin) + "\n", encoding="utf-8")

    try:
        for rang_groupe, groupe in enumerate(groupes, 1):
            bbox = emprise(groupe)
            rivieres = sorted({t.cours_d_eau for t in groupe})
            titre = ", ".join(rivieres[:3]) + ("..." if len(rivieres) > 3 else "")
            debut = time.time()
            log.info("Fenetre %d/%d : %s (%d temoin(s))",
                     rang_groupe, len(groupes), titre, len(groupe))

            try:
                resultat = pipeline.run(cfg, bbox)
            except Exception as exc:  # noqa: BLE001 - une fenetre en echec ne doit
                echecs += 1           # pas arreter les autres
                faites += 1
                lignes.append(f"  [ECHEC] {titre} : {type(exc).__name__}: {str(exc)[:90]}")
                log.debug("%s", traceback.format_exc())
                _ecrire()
                continue

            segments = resultat["segments"]
            cle = f"terrain-{rang_groupe:02d}"
            export.write(dossier / f"{cle}.geojson", segments, resultat["projected_crs"],
                         cfg.weights, bbox=bbox,
                         threshold=float(cfg.get("scoring.target_threshold", 0.30)))

            comptes = tm.rattacher(groupe, segments, resultat["projected_crs"])
            tm.evaluer(groupe, segments, champ=champ)
            rattaches = [t for t in groupe if t.rang is not None]
            retenus.extend(rattaches)

            lignes.append(
                f"  {titre[:46]:<46}{len(segments):>6} troncons  "
                f"{len(rattaches)}/{len(groupe)} temoin(s)  {time.time() - debut:>4.0f} s")
            # Nommer les temoins perdus, et dire ce qu'on a trouve a leur
            # place. Un simple compte oblige a rouvrir les GeoJSON a la main
            # pour comprendre, et ne distingue pas un geocodage rate d'un
            # toponyme BD TOPO different de celui du fichier de temoins.
            for perdu in groupe:
                if perdu.segment is None and perdu.echec:
                    lignes.append(f"      [perdu] {perdu.nom}")
                    lignes += textwrap.wrap(perdu.echec, LARGEUR - 14,
                                            initial_indent=" " * 14,
                                            subsequent_indent=" " * 14)

            faites += 1
            _ecrire()
    except KeyboardInterrupt:
        log.warning("Interruption demandee apres %d fenetre(s) : le rapport "
                    "partiel reste sur le disque.", faites)
        _ecrire(interrompu=True)
        return chemin

    _ecrire()
    return chemin


def statistiques(retenus: list[tm.Temoin]) -> dict[str, Any]:
    """Les chiffres de la validation, sans mise en forme.

    Extraits du rapport pour qu'une comparaison de ponderations puisse les
    recalculer sans reimprimer trente lignes par variante.
    """
    par_riviere: dict[str, list[float]] = {}
    regions_des_rivieres: dict[str, str] = {}
    for t in retenus:
        par_riviere.setdefault(t.cle_cours_d_eau, []).append(t.rang)
        regions_des_rivieres.setdefault(t.cle_cours_d_eau, region(t.departement))

    medianes_rivieres = [_mediane(v) for v in par_riviere.values()]
    par_region: dict[str, list[float]] = {}
    for cle, valeurs in par_riviere.items():
        par_region.setdefault(regions_des_rivieres.get(cle, "autre"), []).append(
            _mediane(valeurs))
    medianes_regions = {r: _mediane(v) for r, v in par_region.items()}

    sup_riv = sum(1 for v in medianes_rivieres if v > 0.5)
    sup_reg = sum(1 for v in medianes_regions.values() if v > 0.5)
    return {
        "rangs": [t.rang for t in retenus],
        "par_riviere": par_riviere,
        "par_region": par_region,
        "medianes_rivieres": medianes_rivieres,
        "medianes_regions": medianes_regions,
        "mediane_riviere": _mediane(medianes_rivieres) if medianes_rivieres else None,
        "mediane_region": _mediane(list(medianes_regions.values())) if medianes_regions else None,
        "sup_rivieres": sup_riv,
        "sup_regions": sup_reg,
        "p_rivieres": binomiale_sup(sup_riv, len(medianes_rivieres)),
        "p_regions": binomiale_sup(sup_reg, len(medianes_regions)),
    }


def _rendre(retenus: list[tm.Temoin], echecs: int) -> list[str]:
    if not retenus:
        return ["  Aucun temoin rattache : rien a evaluer.",
                "  Verifiez que le geocodage a abouti et que les noms de cours",
                "  d'eau du fichier correspondent a ceux de la BD TOPO."]

    st = statistiques(retenus)
    rangs = st["rangs"]
    par_riviere = st["par_riviere"]
    medianes_rivieres = st["medianes_rivieres"]

    lignes = [
        f"  {len(retenus)} temoin(s) rattache(s) sur {len(par_riviere)} cours d'eau"
        + (f", {echecs} fenetre(s) en echec" if echecs else ""),
        "",
        f"  Rang median par temoin        {_mediane(rangs):.3f}   (0,5 = hasard)",
        f"  Rang median par cours d'eau   {_mediane(medianes_rivieres):.3f}   "
        "<- le chiffre qui compte",
        "",
        f"  Temoins dans le decile sup.   {sum(1 for r in rangs if r >= 0.9) / len(rangs):.0%}"
        f"   soit {sum(1 for r in rangs if r >= 0.9) / len(rangs) / 0.10:.1f}x le hasard",
        f"  Temoins dans le quartile sup. {sum(1 for r in rangs if r >= 0.75) / len(rangs):.0%}"
        f"   soit {sum(1 for r in rangs if r >= 0.75) / len(rangs) / 0.25:.1f}x le hasard",
    ]

    # Le detail par niveau de fiabilite : si le signal tient surtout aux
    # temoins « faible », il ne vaut pas grand-chose.
    lignes += ["", "  Par fiabilite de la source :",
               f"    {'fiabilite':<12}{'temoins':>9}{'rang median':>14}"]
    for niveau in ("haute", "moyenne", "faible"):
        niveaux = [t.rang for t in retenus if t.fiabilite == niveau]
        if niveaux:
            lignes.append(f"    {niveau:<12}{len(niveaux):>9}{_mediane(niveaux):>14.3f}")

    lignes += ["", "  Par cours d'eau, du mieux classe au moins bien :",
               f"    {'cours d eau':<26}{'temoins':>9}{'rang median':>14}"]
    for cle, valeurs in sorted(par_riviere.items(), key=lambda kv: -_mediane(kv[1])):
        lignes.append(f"    {cle[:26]:<26}{len(valeurs):>9}{_mediane(valeurs):>14.3f}")

    par_region = st["par_region"]
    medianes_regions = st["medianes_regions"]
    sup_riv, sup_reg = st["sup_rivieres"], st["sup_regions"]
    lignes += ["", "  Par region -- lecture la plus severe, une voix par massif :",
               f"    {'region':<18}{'rivieres':>9}{'rang median':>14}"]
    for nom, valeur in sorted(medianes_regions.items(), key=lambda kv: -kv[1]):
        marque = "+" if valeur > 0.5 else "-"
        lignes.append(f"  {marque} {nom:<18}{len(par_region[nom]):>9}{valeur:>14.3f}")
    lignes += [
        "",
        f"  Test des signes, cours d'eau   {sup_riv}/{len(medianes_rivieres)} "
        f"au-dessus du hasard   p = {binomiale_sup(sup_riv, len(medianes_rivieres)):.4f}",
        f"  Test des signes, regions       {sup_reg}/{len(medianes_regions)} "
        f"au-dessus du hasard   p = {binomiale_sup(sup_reg, len(medianes_regions)):.4f}"
        "   <- le p qui compte",
    ]

    lignes += ["", "  " + "-" * (LARGEUR - 4)]
    if len(par_riviere) < 8:
        lignes.append(f"  Reserve : {len(par_riviere)} cours d'eau ne fondent pas une")
        lignes.append("  statistique. Ce chiffre indique une tendance.")
    lignes += [
        "  Les temoins viennent pour l'essentiel de la litterature d'orpaillage",
        "  de loisir : imprecis, non verifies, parfois commerciaux. Leur vertu",
        "  -- decisive -- est d'etre INDEPENDANTS des entrees du modele. Un rang",
        "  median par cours d'eau nettement au-dessus de 0,5 signifie que le",
        "  modele classe haut des endroits ou l'on ramasse reellement de l'or.",
    ]
    return lignes
