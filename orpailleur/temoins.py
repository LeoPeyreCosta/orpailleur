"""Temoins d'orpaillage : la seule verite terrain non circulaire dont on dispose.

La validation par les gites du BRGM tourne a vide. Elle ne retient comme temoin
alluvionnaire qu'un gite aurifere situe a moins de soixante metres d'un cours
d'eau -- sans ce filtre, on validerait un modele d'or filonien avec les gites
filoniens qu'il a deja en entree. Or le BRGM catalogue precisement des gites
filoniens, a flanc de coteau : sur les quatre zones de controle, UN SEUL temoin
passait le filtre, et un rang median calcule sur un point ne fonde rien.

Les temoins d'orpaillage ont la propriete qui manquait : ils sont independants
des entrees du modele, et ils portent sur l'or *alluvionnaire*, qui est ce
qu'on modelise. Ils sont en revanche imprecis -- a l'echelle d'une riviere ou
d'un troncon entre deux communes -- et pour l'essentiel non verifies.

D'ou le rattachement retenu ici : on ne cherche pas le troncon le plus proche
du point, mais **le troncon du cours d'eau nomme** le plus proche. Le nom fait
le travail que la coordonnee ne peut pas faire, et une precision kilometrique
suffit alors. C'est aussi ce qui permet de ne geocoder qu'a la commune, sans
inventer de decimales.
"""

from __future__ import annotations

import csv
import json
import logging
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import requests
from shapely.geometry import Point
from shapely.strtree import STRtree

from .geo import transformer

log = logging.getLogger(__name__)

FICHIER_PAR_DEFAUT = Path(__file__).resolve().parent.parent / "config" / "temoins_orpaillage.csv"
CACHE_PAR_DEFAUT = Path(__file__).resolve().parent.parent / "config" / ".temoins_geocodes.json"

API_ADRESSE = "https://api-adresse.data.gouv.fr/search/"

# Rayon de rattachement au cours d'eau NOMME. Genereux a dessein : le centroide
# d'une commune peut se trouver a plusieurs kilometres de la riviere qui la
# traverse, et c'est le nom qui garantit qu'on ne se trompe pas de cours d'eau.
RAYON_NOMME_M = 8000.0

# Rayon de repli, sans correspondance de nom. Beaucoup plus serre, parce que
# rien ne garantit alors qu'il s'agit du bon cours d'eau : au-dela, mieux vaut
# renoncer au temoin que le rattacher au hasard.
RAYON_ANONYME_M = 400.0

_ARTICLES = ("le ", "la ", "les ", "l'", "l’", "du ", "de ", "d'", "d’")


def _normaliser(texte: str | None) -> str:
    """Reduit un nom de cours d'eau a une forme comparable.

    La BD TOPO ecrit « le Gardon d'Anduze », le fichier de temoins « Gardon
    d'Anduze » ; « l'Ariège » et « Ariege » designent la meme riviere. On
    enleve donc accents, apostrophes et articles de tete.
    """
    if not texte:
        return ""
    sans_accent = "".join(c for c in unicodedata.normalize("NFD", texte)
                          if unicodedata.category(c) != "Mn")
    reduit = sans_accent.lower().replace("'", " ").replace("’", " ").replace("-", " ")
    reduit = " ".join(reduit.split())
    for article in _ARTICLES:
        propre = article.replace("'", " ").replace("’", " ").strip()
        if reduit.startswith(propre + " "):
            reduit = reduit[len(propre) + 1:]
            break
    return reduit


@dataclass
class Temoin:
    nom: str
    cours_d_eau: str
    commune: str
    departement: str
    nature: str
    fiabilite: str
    source: str
    lon: float | None = None
    lat: float | None = None
    # Renseignes par le rattachement.
    segment: Any = None
    distance_m: float | None = None
    par_le_nom: bool = False
    rang: float | None = None
    note: float | None = None
    # Pourquoi ce temoin n'a pas trouve son cours d'eau. Un compte d'echecs
    # n'apprend rien : il faut savoir ce qu'on a trouve a la place.
    echec: str | None = None

    @property
    def cle_cours_d_eau(self) -> str:
        return _normaliser(self.cours_d_eau)


def charger(chemin: str | Path | None = None) -> list[Temoin]:
    """Lit le fichier de temoins, commentaires « # » ignores."""
    chemin = Path(chemin) if chemin else FICHIER_PAR_DEFAUT
    with open(chemin, "r", encoding="utf-8") as fh:
        lignes = [l for l in fh if not l.lstrip().startswith("#") and l.strip()]

    temoins = []
    for row in csv.DictReader(lignes):
        if not (row.get("cours_d_eau") or "").strip():
            continue
        temoins.append(Temoin(
            nom=(row.get("nom") or "").strip(),
            cours_d_eau=(row.get("cours_d_eau") or "").strip(),
            commune=(row.get("commune") or "").strip(),
            departement=(row.get("departement") or "").strip(),
            nature=(row.get("nature") or "").strip(),
            fiabilite=(row.get("fiabilite") or "").strip(),
            source=(row.get("source") or "").strip(),
            lon=_flottant(row.get("lon")),
            lat=_flottant(row.get("lat")),
        ))
    return temoins


def _flottant(valeur: str | None) -> float | None:
    try:
        return float(valeur)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def geocoder(temoins: Sequence[Temoin], cache: str | Path | None = None,
             timeout_s: float = 20.0) -> int:
    """Complete les coordonnees manquantes par la commune, via l'API Adresse.

    Le fichier de temoins ne porte volontairement pas de coordonnees : les
    ecrire de memoire produirait de la fausse precision. Le centroide de la
    commune suffit, puisque le rattachement se fait ensuite par le NOM du cours
    d'eau. Les reponses sont mises en cache : le geocodage ne depend pas du
    passage, et rien ne justifie de solliciter le service a chaque controle.
    """
    chemin_cache = Path(cache) if cache else CACHE_PAR_DEFAUT
    connus: dict[str, list[float]] = {}
    if chemin_cache.exists():
        try:
            connus = json.loads(chemin_cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            connus = {}

    obtenus = 0
    for temoin in temoins:
        if temoin.lon is not None and temoin.lat is not None:
            continue
        cle = f"{temoin.commune}|{temoin.departement}"
        if cle not in connus:
            coord = _interroger_adresse(temoin, timeout_s)
            if coord is None:
                continue
            connus[cle] = coord
        temoin.lon, temoin.lat = connus[cle]
        obtenus += 1

    try:
        chemin_cache.write_text(json.dumps(connus, ensure_ascii=False, indent=1),
                                encoding="utf-8")
    except OSError:
        log.warning("Cache de geocodage non ecrit (%s).", chemin_cache)
    return obtenus


def _interroger_adresse(temoin: Temoin, timeout_s: float) -> list[float] | None:
    """Centroide d'une commune, en verifiant le departement.

    Plusieurs communes francaises portent le meme nom ; le code de departement
    lu dans le champ `context` de la reponse permet de trancher au lieu de
    prendre aveuglement le premier resultat.
    """
    try:
        reponse = requests.get(API_ADRESSE,
                               params={"q": temoin.commune, "type": "municipality",
                                       "limit": "8"},
                               timeout=timeout_s)
        reponse.raise_for_status()
        entites = (reponse.json() or {}).get("features") or []
    except (requests.RequestException, ValueError) as exc:
        log.warning("Geocodage de %s impossible (%s).", temoin.commune, str(exc)[:120])
        return None

    for entite in entites:
        contexte = str((entite.get("properties") or {}).get("context") or "")
        if temoin.departement and not contexte.startswith(temoin.departement):
            continue
        coord = (entite.get("geometry") or {}).get("coordinates")
        if coord and len(coord) >= 2:
            return [float(coord[0]), float(coord[1])]

    log.warning("Commune %s (%s) introuvable : temoin « %s » sans coordonnees.",
                temoin.commune, temoin.departement, temoin.nom)
    return None


def rattacher(temoins: Sequence[Temoin], segments, projected_crs: str) -> dict[str, int]:
    """Rattache chaque temoin au troncon du cours d'eau nomme le plus proche.

    Le rattachement par le nom est ce qui rend exploitable une position connue
    a la commune pres. A defaut de nom concordant, le repli est etroit : il
    faut que le troncon le plus proche de tous soit a la fois sans nom et a
    moins de RAYON_ANONYME_M, ce qui revient a dire que le cours d'eau qui
    passe la n'est pas nomme par la BD TOPO. Toute formulation plus souple
    rattache le temoin au premier ruisseau venu, et un temoin mal rattache est
    pire qu'un temoin perdu -- il fausse la validation dans le sens qui la
    flatte.

    Les temoins non rattaches repartent avec un `echec` qui dit ce qu'on a
    trouve a leur place : sans cela, un simple compte oblige a rouvrir les
    GeoJSON a la main pour savoir si c'est le geocodage ou le toponyme qui a
    manque.
    """
    comptes = {"par_le_nom": 0, "par_la_distance": 0, "sans_coordonnees": 0,
               "hors_emprise": 0}
    if not segments:
        return comptes

    tr = transformer("EPSG:4326", projected_crs)
    geometries = [s.geometry for s in segments]
    arbre = STRtree(geometries)
    noms = [_normaliser((s.props or {}).get("nom")) for s in segments]

    for temoin in temoins:
        temoin.echec = None
        if temoin.lon is None or temoin.lat is None:
            comptes["sans_coordonnees"] += 1
            temoin.echec = "pas de coordonnees : geocodage en echec"
            continue
        x, y = tr.transform(temoin.lon, temoin.lat)
        point = Point(x, y)

        meilleur, distance_min = None, float("inf")
        cle = temoin.cle_cours_d_eau
        for idx in arbre.query(point.buffer(RAYON_NOMME_M)):
            idx = int(idx)
            if not _memes_eaux(cle, noms[idx]):
                continue
            distance = geometries[idx].distance(point)
            if distance < distance_min:
                meilleur, distance_min = idx, distance

        if meilleur is not None and distance_min <= RAYON_NOMME_M:
            temoin.segment = segments[meilleur]
            temoin.distance_m = distance_min
            temoin.par_le_nom = True
            comptes["par_le_nom"] += 1
            continue

        # Repli par la distance, mais sur un troncon SANS NOM uniquement.
        # Sans cette reserve, un temoin dont la riviere n'est pas dans
        # l'emprise se rattache au cours d'eau le plus proche, quel qu'il
        # soit : l'Arize se retrouvait rattachee au Salat. Un temoin mal
        # rattache est pire qu'un temoin perdu, parce qu'il fausse la
        # validation dans le sens qui la flatte.
        # La condition est volontairement forte : le troncon le PLUS PROCHE DE
        # TOUS doit etre sans nom. Autrement dit « ce qui passe ici n'a pas de
        # nom », et non « il existe un anonyme dans les parages ». Chercher le
        # plus proche parmi les seuls anonymes paraissait plus fidele a
        # l'intention, et rattachait l'Arize -- absente de l'emprise -- au
        # premier ruisseau venu a 200 m du centre du village. Un temoin mal
        # rattache est pire qu'un temoin perdu : voir le cas de regression
        # « un temoin dont la riviere est absente ».
        idx = arbre.nearest(point)
        if idx is not None:
            idx = int(idx)
            distance = geometries[idx].distance(point)
            if not noms[idx] and distance <= RAYON_ANONYME_M:
                temoin.segment = segments[idx]
                temoin.distance_m = distance
                comptes["par_la_distance"] += 1
                continue

        comptes["hors_emprise"] += 1
        temoin.echec = _diagnostiquer(point, geometries, noms, segments, cle)
    return comptes


def _diagnostiquer(point, geometries, noms, segments, cle: str) -> str:
    """Dit POURQUOI un temoin n'a pas trouve son cours d'eau.

    Compter les echecs n'apprend rien. « Deux temoins sans troncon du bon cours
    d'eau » a coute deux allers-retours pour finir par decouvrir que la BD TOPO
    nommait la riviere autrement.

    On liste les cours d'eau NOMMES les plus proches, et non le troncon le plus
    proche : a Mialet, le plus proche etait le « Ruisseau des Gardies » a 28 m,
    un fosse qui n'apprenait rien, tandis que le toponyme cherche se trouvait
    quelques centaines de metres plus loin. Trois noms suffisent a reconnaitre
    la riviere et a corriger le fichier de temoins.

    Le parcours est complet plutot qu'indexe : il ne concerne que les temoins
    deja en echec, une poignee par fenetre.
    """
    homonyme, d_homonyme = None, float("inf")
    par_nom: dict[str, float] = {}
    for idx, geometrie in enumerate(geometries):
        distance = geometrie.distance(point)
        brut = (segments[idx].props or {}).get("nom")
        if brut and distance < par_nom.get(brut, float("inf")):
            par_nom[brut] = distance
        if distance < d_homonyme and _memes_eaux(cle, noms[idx]):
            homonyme, d_homonyme = idx, distance

    if homonyme is not None:
        return (f"« {cle} » est bien dans la fenetre, mais a "
                f"{d_homonyme / 1000:.1f} km du point geocode "
                f"(limite {RAYON_NOMME_M / 1000:.0f} km) : commune mal placee")
    if not par_nom:
        return "aucun cours d'eau nomme dans la fenetre"

    proches = sorted(par_nom.items(), key=lambda couple: couple[1])[:3]
    liste = ", ".join(f"« {nom} » a {_distance_lisible(d)}" for nom, d in proches)
    return (f"aucun troncon nomme « {cle} » dans la fenetre. Nommes les plus "
            f"proches du point : {liste}")


def _distance_lisible(metres: float) -> str:
    return f"{metres:.0f} m" if metres < 1000 else f"{metres / 1000:.1f} km"


def _memes_eaux(cle: str, nom_troncon: str) -> bool:
    """Deux noms designent-ils le meme cours d'eau ?

    La comparaison porte sur des MOTS entiers, et non sur des sous-chaines.
    Une premiere version comparait les chaines : « le Gard » reconnaissait
    alors « le Gardon d'Anduze », qui est une autre riviere, et « le Lez »
    aurait reconnu « la Leze ». Un temoin mal rattache fausse la validation
    dans le sens le plus insidieux -- il la fait paraitre bonne.

    Tous les mots du nom le plus court doivent donc figurer dans l'autre, et
    l'un d'eux au moins faire quatre caracteres, pour qu'une particule isolee
    ne suffise pas.
    """
    mots_cle = set(cle.split())
    mots_troncon = set(nom_troncon.split())
    if not mots_cle or not mots_troncon:
        return False
    court, long = ((mots_cle, mots_troncon) if len(mots_cle) <= len(mots_troncon)
                   else (mots_troncon, mots_cle))
    if not court <= long:
        return False
    return max(len(mot) for mot in court) >= 4


class _SegmentLu:
    """Troncon relu depuis un GeoJSON, avec l'interface qu'attend `rattacher`."""

    __slots__ = ("geometry", "props", "metrics")

    def __init__(self, geometry, props: dict[str, Any]):
        self.geometry = geometry
        self.props = props
        self.metrics = props


def charger_segments(chemin, projected_crs: str = "EPSG:2154") -> list[_SegmentLu]:
    """Relit les troncons d'un GeoJSON produit par « analyser », en metrique."""
    from shapely.geometry import shape

    from .geo import reproject
    from .validation import load_geojson

    segments = []
    for feat in load_geojson(chemin):
        if not feat.get("geometry"):
            continue
        props = feat.get("properties") or {}
        segments.append(_SegmentLu(
            reproject(shape(feat["geometry"]), "EPSG:4326", projected_crs), props))
    return segments


def _percentile(valeur: float, distribution: Sequence[float]) -> float:
    """Part de la distribution que cette valeur domine, de 0 a 1."""
    if not distribution:
        return 0.0
    dessous = sum(1 for v in distribution if v < valeur)
    egaux = sum(1 for v in distribution if v == valeur)
    return (dessous + egaux / 2.0) / len(distribution)


def evaluer(temoins: Sequence[Temoin], segments, champ: str = "score") -> dict[str, Any]:
    """Classe les temoins rattaches dans la distribution des scores."""
    distribution = [s.metrics.get(champ, 0.0) for s in segments]
    rattaches = [t for t in temoins if t.segment is not None]
    for temoin in rattaches:
        temoin.note = temoin.segment.metrics.get(champ, 0.0)
        temoin.rang = _percentile(temoin.note, distribution)

    resultat: dict[str, Any] = {
        "champ": champ,
        "nb_segments": len(segments),
        "nb_temoins": len(rattaches),
        "temoins": sorted(rattaches, key=lambda t: -(t.rang or 0.0)),
    }
    if not rattaches:
        return resultat

    rangs = sorted(t.rang or 0.0 for t in rattaches)
    milieu = len(rangs) // 2
    resultat["rang_median"] = (rangs[milieu] if len(rangs) % 2
                               else (rangs[milieu - 1] + rangs[milieu]) / 2.0)
    resultat["part_decile"] = sum(1 for r in rangs if r >= 0.9) / len(rangs)
    resultat["part_quartile"] = sum(1 for r in rangs if r >= 0.75) / len(rangs)
    return resultat


def rendre(resultat: dict[str, Any], comptes: dict[str, int] | None = None) -> str:
    """Met en forme l'evaluation par les temoins d'orpaillage."""
    lignes = ["Confrontation aux temoins d'orpaillage",
              "-" * 62,
              f"  {resultat['nb_segments']} troncon(s) analyse(s), champ « {resultat['champ']} »"]
    if comptes:
        lignes.append(
            f"  temoins : {comptes.get('par_le_nom', 0)} rattache(s) par le nom du cours "
            f"d'eau, {comptes.get('par_la_distance', 0)} par la distance seule ; "
            f"{comptes.get('hors_emprise', 0)} hors de l'emprise, "
            f"{comptes.get('sans_coordonnees', 0)} sans coordonnees")

    if not resultat["nb_temoins"]:
        lignes += ["", "  Aucun temoin dans cette emprise : evaluation impossible.",
                   "  C'est le cas normal d'une zone que le fichier de temoins ne",
                   "  couvre pas. Ajoutez-y vos propres trouvailles."]
        return "\n".join(lignes)

    hasard_decile = resultat["part_decile"] / 0.10
    hasard_quartile = resultat["part_quartile"] / 0.25
    lignes += [
        "",
        f"  Rang median des temoins    {resultat['rang_median']:.3f}   (0,5 = hasard)",
        f"  Part dans le decile sup.   {resultat['part_decile']:.0%}   "
        f"soit {hasard_decile:.1f}x le hasard",
        f"  Part dans le quartile sup. {resultat['part_quartile']:.0%}   "
        f"soit {hasard_quartile:.1f}x le hasard",
        "",
        "  Temoins, du mieux classe au moins bien :",
    ]
    for temoin in resultat["temoins"][:20]:
        voie = "nom" if temoin.par_le_nom else "dist"
        lignes.append(
            f"    rang {temoin.rang:.3f}  note {temoin.note:.3f}  [{voie}] "
            f"{temoin.fiabilite:<8}{temoin.nom[:44]}")

    lignes += ["", "  " + "-" * 58]
    if resultat["nb_temoins"] < 8:
        lignes += [f"  Reserve : {resultat['nb_temoins']} temoin(s) ne fondent aucune",
                   "  conclusion statistique. Ce chiffre indique une tendance."]
    lignes += [
        "  Ces temoins viennent pour l'essentiel de la litterature d'orpaillage",
        "  de loisir : imprecis, non verifies, parfois commerciaux. Leur seule",
        "  vertu -- decisive -- est d'etre INDEPENDANTS des entrees du modele.",
        "  Un rang median nettement au-dessus de 0,5 signifie que le modele",
        "  classe haut des endroits ou l'on ramasse reellement de l'or.",
    ]
    return "\n".join(lignes)
