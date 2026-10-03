"""Cas qui ont deja casse, et ne doivent plus casser.

Chaque test correspond a une panne constatee sur des donnees reelles. Le banc
d'essai synthetique ne les avait pas vus, parce qu'il fabriquait des donnees
trop propres : geometries en deux dimensions, natures toutes identiques,
largeurs constantes. C'est precisement ce que ces cas corrigent.

Lancement : ./orp  n'expose pas les tests, utiliser
    .venv/bin/python tests/test_regressions.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shapely.geometry import LineString, Point, box, mapping

from orpailleur.geo import force_2d, reproject
from orpailleur.geom import network, segmentation
from orpailleur.pipeline import (_greffer_contexte, _mesurer_largeurs,
                                 _propager_geochimie, _secteur_amont)
from orpailleur.scoring import criteria
from orpailleur.config import Config
from orpailleur.scoring import model
from orpailleur import temoins as tm
from orpailleur import terrain
from orpailleur.sources.bassins import BassinsLayer
from orpailleur.sources.geochimie import (MIN_STATIONS_FOND, GeochimieLayer,
                                          facteur_unite, note_utile)
from orpailleur.sources.geology import GeologyLayer, classify
from orpailleur.sources.gites import OccurrenceLayer
from orpailleur.sources.hydro import _NATURES_EXCLUES, _normalise_bdtopo, _parse_width
from orpailleur.sources.surfaces import SurfacesEau

ECHECS: list[str] = []


def verifier(condition: bool, libelle: str) -> None:
    marque = "ok " if condition else "ECHEC"
    print(f"  [{marque}] {libelle}")
    if not condition:
        ECHECS.append(libelle)


def cas_geometries_3d():
    """Un brin melangeant un troncon nodé (2D) et un troncon intact (3D).

    La BD TOPO livre des geometries avec altitude ; le nodage, qui reconstruit
    des points, produit du 2D. Assembler les deux levait
    "inhomogeneous shape" au bout de plusieurs minutes de traitement.
    """
    print("\nGeometries 3D de la BD TOPO melangees a du 2D reconstruit")

    principal = LineString([(500, 1200, 310.0), (500, 600, 295.0), (500, 0, 280.0)])
    affluent = LineString([(0, 900, 340.0), (500, 600, 295.0)])  # rejoint au milieu
    feats = [
        {"geometry": force_2d(principal), "properties": {"nom": "principal"}},
        {"geometry": force_2d(affluent), "properties": {"nom": "affluent"}},
    ]
    verifier(not any(f["geometry"].has_z for f in feats),
             "les geometries sont ramenees en 2D des l'entree")

    net = network.build(feats, snap_m=2.0)
    net.orient_by_elevation({e.index: (400.0, 300.0) for e in net.edges})
    accumulation = net.upstream_length()
    chains, segments = segmentation.segment_network(net, accumulation, 200.0)
    verifier(len(chains) >= 1 and len(segments) > 0,
             f"le reseau se chaine et se segmente ({len(chains)} brins, {len(segments)} troncons)")
    verifier(not any(c.geometry.has_z for c in chains),
             "aucun brin assemble ne porte de composante Z")


def cas_assemblage_resistant():
    """L'assemblage ne doit pas dependre du nettoyage amont."""
    print("\nAssemblage d'aretes de dimensions differentes")

    feats = [{"geometry": LineString([(0, 0, 5.0), (0, 500, 4.0)]), "properties": {}},
             {"geometry": LineString([(0, 500), (0, 1000)]), "properties": {}}]
    net = network.build(feats, snap_m=2.0)
    try:
        chains = segmentation.build_chains(net, net.upstream_length())
        verifier(all(not c.geometry.has_z for c in chains),
                 "un melange 2D/3D residuel est absorbe sans erreur")
    except ValueError as exc:
        verifier(False, f"assemblage en echec : {str(exc)[:60]}")


def cas_natures_conservees():
    """Une riviere aux berges amenagees reste une riviere."""
    print("\nFiltrage des natures de troncons")

    def garde(nature: str) -> bool:
        feat = {"geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
                "properties": {"nature": nature, "fictif": False, "cleabs": "x"}}
        return _normalise_bdtopo(feat, {"keep_only_natural": True}) is not None

    verifier(garde("Écoulement canalisé"),
             "« Ecoulement canalise » est conserve : c'est une riviere amenagee")
    verifier(garde("Ecoulement naturel"), "« Ecoulement naturel » est conserve")
    verifier(not garde("Canal"), "« Canal » est ecarte")
    verifier(not garde("Aqueduc"), "« Aqueduc » est ecarte")
    verifier("écoulement canalisé" not in _NATURES_EXCLUES,
             "la liste d'exclusion ne contient pas les ecoulements canalises")


def cas_troncons_fictifs():
    """Les troncons fictifs portent la continuite du reseau."""
    print("\nConservation des troncons fictifs")

    feat = {"geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
            "properties": {"nature": "Ecoulement naturel", "fictif": True, "cleabs": "x"}}
    resultat = _normalise_bdtopo(feat, {"keep_only_natural": True})
    verifier(resultat is not None, "un troncon fictif n'est plus supprime")
    verifier(bool(resultat and resultat["properties"]["fictif"]),
             "il reste signale comme fictif")


def cas_largeurs():
    """Les classes de largeur sont accentuees dans la BD TOPO."""
    print("\nLecture de la classe de largeur")
    verifier(_parse_width({"classe_de_largeur": "Entre 5 et 15 mètres"}) == 10.0,
             "« Entre 5 et 15 mètres » vaut 10 m")
    verifier(_parse_width({"classe_de_largeur": "Sans objet"}) is None,
             "« Sans objet » ne produit pas de largeur")


def cas_lithologie_non_diluee():
    """Une lithologie ne se dilue pas comme un filon.

    L'equation de Hawkes dilue une anomalie ponctuelle dans le sediment sterile
    qui l'entoure. Une lithologie couvre une surface : quand tout le bassin
    amont est granitique, il n'y a pas de sterile ou se diluer. Appliquer la
    dilution aux deux ecrasait tout indice lithologique des que le cours d'eau
    grandissait -- c'est-a-dire la ou l'orpaillage se pratique.
    """
    print("\nDilution des indices etendus")
    # Meme configuration, meme rapport de bassins (1 km draine par la source,
    # 100 km au troncon), une seule difference : la nature de l'indice.
    petit, grand = 1_000.0, 100_000.0
    litho = criteria.upstream_source_score(
        [("source_moderee", 0.0, petit, "micaschiste")], 25_000.0, grand, 0.5)
    filon = criteria.upstream_source_score(
        [("gite_autre", 0.0, petit, "gite")], 25_000.0, grand, 0.5)

    verifier(abs(litho - criteria.POIDS_INDICE["source_moderee"]) < 1e-3,
             "une lithologie amont garde tout son poids sur un grand bassin")
    verifier(filon < criteria.POIDS_INDICE["gite_autre"] * 0.2,
             "un gite ponctuel, lui, reste dilue par le rapport des bassins")
    verifier(litho > filon,
             "l'indice etendu l'emporte donc sur l'indice ponctuel plus faible")

    # Et ce qui est affiche doit etre ce qui a compte.
    gagnante = criteria.meilleure_contribution(
        [("gite_autre", 0.0, petit, "gite"),
         ("source_moderee", 0.0, petit, "micaschiste")], 25_000.0, grand, 0.5)
    verifier(gagnante is not None and gagnante[0] == "source_moderee",
             "la contribution affichee est celle qui porte le score")


def _reseau_deux_tetes():
    """Deux ruisseaux paralleles coulant vers l'est, l'un touchant le bord."""
    traits = [
        # tete a x=0, sur le bord ouest de l'emprise
        {"geometry": LineString([(0, 500), (3_000, 500)]), "properties": {}},
        # tete a x=5000, en plein milieu
        {"geometry": LineString([(5_000, 2_000), (8_000, 2_000)]), "properties": {}},
    ]
    return network.build(traits, snap_m=2.0)


def cas_contexte_amont():
    """Une tete posee sur le bord de l'emprise n'est pas une source.

    C'est le point ou un bassin qu'on n'a pas acquis se deverse dans le reseau
    connu. Le Salat entre dans la fenetre en drainant deja des centaines de
    kilometres carres de socle pyreneen : ne rien lui accorder revient a le
    declarer sterile faute de l'avoir regarde.
    """
    print("\nContexte regional des tetes de reseau coupees")
    reseau = _reseau_deux_tetes()
    verifier(len(reseau.tetes()) == 2, "les deux ruisseaux sont bien des tetes de reseau")

    secteur = _secteur_amont(reseau.edges[0], 20_000.0)
    verifier(secteur is not None and secteur.contains(Point(-10_000, 500)),
             "le secteur s'ouvre vers l'amont")
    verifier(secteur is not None and not secteur.contains(Point(10_000, 500)),
             "et pas vers l'aval")

    # Socle a l'ouest, couvrant tout le demi-disque amont de la premiere tete.
    socle = box(-40_000, -40_000, -100, 40_000)
    formations = GeologyLayer([socle], ["micaschistes"], ["source_moderee"])
    vide = OccurrenceLayer([], [], [])

    classes = {0: [], 1: []}
    greffes = _greffer_contexte(reseau, classes, formations, vide,
                                (0.0, 0.0, 10_000.0, 10_000.0), 20_000.0)
    verifier(greffes == 1, "une seule tete est greffee : celle qui touche le bord")
    verifier(any(e[0] == "contexte_source_moderee" for e in classes[0]),
             "elle herite du socle situe en amont du bord")
    verifier(classes[1] == [],
             "la tete interieure, elle, est une vraie source et n'herite de rien")
    verifier(all(e[2] > 0 for e in classes[0]),
             "l'indice greffe porte une distance : il est vu au-dela du reseau")
    verifier(criteria.POIDS_INDICE["contexte_source_moderee"]
             < criteria.POIDS_INDICE["source_moderee"],
             "et il pese moins qu'une lithologie reellement traversee")


def cas_classement_lithologique():
    """« quartz » ne doit pas promouvoir les quartzites.

    Le mot etait cherche tel quel dans la liste des encaissants filoniens, et
    se trouve contenu dans « quartzite » : tout gres metamorphise etait donc
    classe au rang d'encaissant filonien, soit le poids d'indice le plus fort
    apres un gite recense. Sur une zone temoin sterile, un seul polygone de
    quartzite suffisait a ruiner la demonstration.
    """
    print("\nClassement lithologique")
    litho = Config.load(None).section("lithology")
    attendus = {
        # Descriptions reellement publiees par LITHO_1M_SIMPLIFIEE, relevees
        # par la sonde sur les quatre zones de controle.
        "Granites | Roches Magmatiques | 8": "source_moderee",
        "Gneiss | Roches Métamorphiques | 10": "source_moderee",
        "Grès | Roches Sédimentaires | 5": "neutre",
        "Craie | Roches Sédimentaires | 3": "defavorable",
        # Rattrapage par la famille : nom de roche absent de la liste de mots.
        "Amphibolites et eclogites | Roches Métamorphiques | 11": "source_moderee",
        # Mais pas les roches magmatiques : les basaltes du Massif central
        # sont magmatiques et steriles, les ranger en encaissant favorable
        # fabriquerait des cibles dans toute l'Auvergne.
        "Basaltes | Roches Magmatiques | 7": "neutre",
        "Quartzites et gres quartzeux": "source_moderee",
        "Filons de quartz aurifere": "source_forte",
        "Veine de quartz a arsenopyrite": "source_forte",
        "Micaschistes et gneiss": "source_moderee",
        "Craie blanche a silex": "defavorable",
        "Alluvions recentes, sables et graviers": "placer",
    }
    for description, attendu in attendus.items():
        obtenu = classify(description, litho)
        verifier(obtenu == attendu,
                 f"« {description} » -> {attendu}"
                 + ("" if obtenu == attendu else f" (obtenu : {obtenu})"))


class _FauxTroncon:
    def __init__(self, index, mid_m, props):
        self.index, self.mid_m, self.props = index, mid_m, props
        self.chain_id, self.edge_index = 0, 0


class _FauxBrin:
    def __init__(self, geometry):
        self.geometry = geometry


def cas_largeur_des_plans_deau():
    """La largeur d'un etang n'est pas la largeur du lit qui le traverse.

    La couche des surfaces en eau porte aussi les etangs et les retenues. Le
    polygone mesure sous un troncon qui en traverse un est celui du plan d'eau,
    large de plusieurs dizaines de metres la ou le ruisseau en fait deux. Prise
    pour une largeur de lit, cette valeur fausse quatre criteres a la fois --
    fenetre de courbure, rapport rayon/largeur, pente de regime, rapport
    d'encaissement. Sur le banc synthetique, un troncon de 7 m passait pour 128.
    """
    print("\nLargeur mesuree sur un plan d'eau")
    axe = LineString([(0, 0), (1_000, 0)])
    brins = {0: _FauxBrin(axe)}
    props = {"classe_de_largeur": "Entre 1 et 5 mètres"}
    troncons = [_FauxTroncon(0, 500.0, props)]

    etang = box(400, -60, 600, 60)
    surfaces = SurfacesEau([etang], ["Plan d'eau"])
    largeurs, natures = _mesurer_largeurs(troncons, brins, surfaces, {0: 3_000.0})

    verifier(largeurs[0] < 10.0,
             f"le lit garde sa largeur estimee ({largeurs[0]:.1f} m), pas celle de l'etang")
    verifier(natures.get(0) == "Plan d'eau",
             "la nature stagnante reste signalee, pour que la penalite s'applique")

    # Une vraie surface d'ecoulement, elle, doit bien etre mesuree.
    riviere = SurfacesEau([box(400, -12, 600, 12)], ["Ecoulement naturel"])
    largeurs, _ = _mesurer_largeurs(troncons, brins, riviere, {0: 3_000.0})
    verifier(largeurs[0] > 20.0,
             f"un lit vif, lui, est bien mesure ({largeurs[0]:.1f} m)")


def cas_geochimie():
    """Une analyse de sediment renseigne l'amont autant que l'aval.

    Ce n'est pas une commodite : c'est la lecture meme d'une campagne de
    sediments de ruisseau. Ce qu'une station mesure a ete erode quelque part en
    amont d'elle, et ce meme materiau continue vers l'aval en se diluant. Les
    stations etant clairsemees -- une dizaine sur une emprise de travail --,
    s'en tenir a l'amont laisserait le critere muet presque partout.
    """
    print("\nGeochimie des sediments")
    couche = GeochimieLayer([], [], [], fond=20.0)
    verifier(couche.anomalie(20.0) == 0.0, "une teneur au fond regional n'est pas une anomalie")
    verifier(0.29 < couche.anomalie(40.0) < 0.31, "le double du fond vaut environ 0,30")
    verifier(couche.anomalie(200.0) == 1.0, "dix fois le fond sature la note")

    # Cinq aretes de 2 km alignees, ecoulement vers l'est. Prelevement au milieu.
    traits = [{"geometry": LineString([(i * 2_000, 0), ((i + 1) * 2_000, 0)]),
               "properties": {}} for i in range(5)]
    reseau = network.build(traits, snap_m=2.0)
    couche = GeochimieLayer([Point(5_000, 20)], [200.0], ["Ruisseau temoin"], fond=20.0)

    anomalies, _comptes = _propager_geochimie(reseau, couche, 300.0, 25_000.0)
    verifier(anomalies.get(2) is not None and anomalies[2][0] == 1.0,
             "l'arete du prelevement porte la note pleine")
    verifier(anomalies.get(0) is not None and anomalies.get(4) is not None,
             "l'amont et l'aval sont tous deux renseignes")
    verifier(anomalies[0][0] < 1.0 and anomalies[4][0] < 1.0,
             "et attenues par la distance")
    verifier(anomalies[2][1] == "Ruisseau temoin",
             "la station qui porte la note est nommee")

    # Le critere ne porte que des preuves positives. L'arsenic trace l'or, il
    # ne l'est pas : une anomalie franche designe une mineralisation, une
    # teneur de fond n'exclut rien.
    verifier(note_utile(0.0) is None,
             "une teneur au fond ne vaut pas zero : elle ne renseigne rien")
    verifier(note_utile(1.0) == 1.0, "une anomalie franche vaut la note pleine")
    verifier(note_utile(0.5) is not None and note_utile(0.5) > 0.5,
             "entre les deux, la note croit sans jamais penaliser")
    verifier(min(v[0] for v in anomalies.values()) >= 0.5,
             "aucune note propagee ne descend sous le point neutre")

    # Une station rattachee mais au fond ne doit rien semer, tout en restant
    # comptee comme rattachee : confondre « pas de station ici » et « une
    # station qui ne dit rien » masquerait la minceur reelle de la couverture.
    au_fond = GeochimieLayer([Point(5_000, 20)], [20.0], ["Au fond"], fond=20.0)
    rien, comptes = _propager_geochimie(reseau, au_fond, 300.0, 25_000.0)
    verifier(rien == {}, "une station au fond n'ensemence pas le reseau de zeros")
    verifier(comptes[0] == 1 and comptes[1] == 0,
             "mais elle est comptee rattachee, et non anomale")

    # Un fond regional est une mediane : sur trois stations, ce n'est pas une
    # statistique mais un tirage. Le controle a vu Saint-Yrieix passer de
    # 13,2 mg/kg sur 29 stations a 5,0 -- le plancher -- sur 3, et un fond
    # effondre rend anomal tout sediment ordinaire.
    verifier(MIN_STATIONS_FOND >= 10,
             f"un fond exige au moins {MIN_STATIONS_FOND} stations")

    # Unites. Trois versions de ce module s'y sont prises, chacune avec une
    # table de libelles ecrite de memoire : elles rejetaient tout en silence,
    # et le critere paraissait sans donnee alors que le service en renvoyait 90
    # sur l'emprise du Salat. Les trois formes ci-dessous sont celles que la
    # sonde a effectivement relevees, et aucune n'avait ete prevue.
    verifier(facteur_unite("mg/(kg MS)") == 1.0,
             "« mg/(kg MS) » : le conditionnement est entre parentheses")
    verifier(facteur_unite("mg(As)/kg") == 1.0,
             "« mg(As)/kg » : l'element dose est entre parentheses au numerateur")
    verifier(facteur_unite("µg/(kg MS)") == 0.001,
             "« µg/(kg MS) » est converti, non rejete")

    verifier(facteur_unite("mg.kg-1") == 1.0, "la notation en exposant se lit aussi")
    verifier(facteur_unite("ppm") == 1.0 and facteur_unite("ppb") == 0.001,
             "les unites sans dimension sont converties")
    verifier(facteur_unite("mg(As)/l") is None,
             "une masse par volume est rejetee, parentheses ou non")
    verifier(facteur_unite("") == 1.0,
             "une unite absente ne fait pas perdre l'analyse : le support 6 suffit")
    verifier(facteur_unite("barils") is None, "une unite inconnue est rejetee, et nommee")

    # Un prelevement hors de portee du reseau ne doit pas etre rattache.
    au_fond = GeochimieLayer([Point(5_000, 20)], [20.0], ["Au fond"], fond=20.0)
    loin = GeochimieLayer([Point(5_000, 4_000)], [200.0], ["Ailleurs"], fond=20.0)
    rien, comptes = _propager_geochimie(reseau, loin, 300.0, 25_000.0)
    verifier(rien == {},
             "un prelevement a 4 km du lit n'est rattache a aucun cours d'eau")
    verifier(comptes == (0, 0, 1, 0),
             "et il est compte hors de l'emprise du reseau, non comme un echec "
             "de rattachement")

    # Une station rattachee mais au fond doit rester comptee comme rattachee :
    # confondre « pas de station ici » et « une station qui ne dit rien »
    # masquerait la minceur reelle de la couverture.
    _rien, comptes = _propager_geochimie(reseau, au_fond, 300.0, 25_000.0)
    verifier(comptes[0] == 1 and comptes[1] == 0,
             "une station au fond est comptee rattachee, mais non anomale")


def cas_critere_absent_nest_pas_nul():
    """Un critere sans donnee doit rester inconnu, jamais valoir zero.

    C'est la meme erreur que celle commise sur les bassins amont tronques :
    l'absence de prelevement n'est pas l'absence d'arsenic, et la compter pour
    nulle reviendrait a declarer sterile ce qu'on n'a pas echantillonne. Les
    stations etant clairsemees, la faute porterait sur la plupart des troncons.
    """
    print("\nUn critere sans donnee reste inconnu")
    poids = {"slope_break": 0.16, "upstream_source": 0.12,
             "anomalie_geochimique": 0.12, "fault_proximity": 0.03}

    sans = model.facteurs({"slope_break": 0.5, "upstream_source": 0.4}, poids)
    verifier(abs(sans["disponibilite"] - 0.4) < 1e-6,
             "sans geochimie, la disponibilite vaut la source amont seule")

    # L'agregateur distingue bien un critere absent d'un critere nul. C'est la
    # propriete qui compte ; le module de geochimie, lui, n'emet jamais zero,
    # parce qu'une teneur de fond ne prouve pas l'absence d'or (voir
    # cas_geochimie).
    nulle = model.facteurs(
        {"slope_break": 0.5, "upstream_source": 0.4, "anomalie_geochimique": 0.0}, poids)
    verifier(nulle["disponibilite"] < sans["disponibilite"],
             "un critere a zero, lui, ferait bien baisser la disponibilite")


def cas_bassin_reel_plutot_que_demi_disque():
    """Le bassin versant reel remplace le demi-disque devine.

    Une tete posee sur le bord de l'emprise draine un terrain qu'on n'a pas
    acquis. Le demi-disque amont l'approchait : il deborde sur les bassins
    voisins et en manque des morceaux. Le polygone de bassin versant donne
    l'emprise exacte, dont on retranche la fenetre deja lue arete par arete.
    """
    print("\nBassin versant reel contre demi-disque")
    fenetre = (0.0, 0.0, 10_000.0, 10_000.0)
    traits = [{"geometry": LineString([(0, 500), (3_000, 500)]), "properties": {}}]
    reseau = network.build(traits, snap_m=2.0)

    # Socle place a l'est-sud-est de la tete : hors du demi-disque amont, qui
    # s'ouvre vers l'ouest, mais bien a l'interieur du bassin versant.
    socle = box(500, -3_000, 3_000, -500)
    formations = GeologyLayer([socle], ["micaschistes"], ["source_moderee"])
    vide = OccurrenceLayer([], [], [])
    contexte = box(-40_000, -40_000, 40_000, 40_000)

    sans = {0: []}
    _greffer_contexte(reseau, sans, formations, vide, fenetre, 20_000.0,
                      BassinsLayer([], []), contexte)
    verifier(sans[0] == [],
             "le demi-disque amont ne voit pas ce socle : il regarde a l'ouest")

    bassins = BassinsLayer([box(-2_000, -3_000, 3_000, 3_000)], ["Bassin temoin"])
    avec = {0: []}
    greffes = _greffer_contexte(reseau, avec, formations, vide, fenetre, 20_000.0,
                                bassins, contexte)
    verifier(greffes == 1 and any(e[0] == "contexte_source_moderee" for e in avec[0]),
             "le bassin versant reel, lui, le trouve")


class _FauxSegment:
    def __init__(self, nom, y, score):
        self.geometry = LineString([(0, y), (10_000, y)])
        self.props = {"nom": nom}
        self.metrics = {"score": score}


def cas_temoins_orpaillage():
    """Un temoin mal rattache est pire qu'un temoin perdu.

    La validation par les gites du BRGM tourne a vide : un seul temoin sur les
    quatre zones de controle. Les temoins d'orpaillage la remplacent, mais ils
    ne sont connus qu'a la commune pres -- c'est donc le NOM du cours d'eau qui
    fait le rattachement, et deux facons de se tromper ont ete trouvees a
    l'essai.
    """
    print("\nTemoins d'orpaillage")

    # 1. Comparer des sous-chaines rattachait « le Gard » au Gardon d'Anduze,
    #    et aurait rattache « le Lez » a la Leze. On compare des mots entiers.
    pieges = {("le Salat", "Salat"): True,
              ("l'Ariège", "Ariege"): True,
              ("le Gardon d'Anduze", "Gardon d'Anduze"): True,
              ("le Gard", "Gardon d'Anduze"): False,
              ("la Lèze", "Lez"): False,
              ("le Gardon d'Alès", "Gardon d'Anduze"): False}
    for (troncon, temoin), attendu in pieges.items():
        obtenu = tm._memes_eaux(tm._normaliser(temoin), tm._normaliser(troncon))
        verifier(obtenu == attendu,
                 f"« {troncon} » {'reconnait' if attendu else 'ignore'} « {temoin} »")

    # 2. Le repli par la distance rattachait l'Arize -- absente de l'emprise --
    #    au Salat, qui passait la. Il ne doit viser qu'un troncon SANS nom.
    segments = [_FauxSegment("le Salat", 0, 0.40), _FauxSegment(None, 200, 0.10)]
    # Les geometries factices sont deja en metres : on neutralise la projection
    # le temps de ce cas. A RESTAURER -- la laisser en place donnait a tout cas
    # suivant un transformateur identite, et « rattacher » comparait alors des
    # degres a un rayon exprime en metres.
    vraie_projection = tm.transformer
    tm.transformer = lambda a, b: type("T", (), {"transform": staticmethod(lambda x, y: (x, y))})

    arize = tm.Temoin("Arize", "Arize", "Le Mas-d'Azil", "09", "o", "moyenne", "s", 0.0, 0.0)
    comptes = tm.rattacher([arize], segments, "EPSG:2154")
    verifier(arize.segment is None and comptes["hors_emprise"] == 1,
             "un temoin dont la riviere est absente n'est rattache a aucune autre")

    # 2 bis. Un temoin perdu doit dire POURQUOI. Le rapport n'annoncait qu'un
    #        compte : « deux temoins sans troncon du bon cours d'eau » a coute
    #        deux allers-retours et l'ouverture des GeoJSON a la main pour
    #        decouvrir que la BD TOPO ne portait pas le nom cherche.
    verifier(bool(arize.echec) and "Salat" in (arize.echec or ""),
             "et il dit ce qu'on a trouve a sa place")

    loin = [_FauxSegment("l'Arize", 20_000, 0.40)]
    egaree = tm.Temoin("Arize", "Arize", "Le Mas-d'Azil", "09", "o", "moyenne", "s", 0.0, 0.0)
    tm.rattacher([egaree], loin, "EPSG:2154")
    verifier(egaree.segment is None and "commune mal placee" in (egaree.echec or ""),
             "une riviere presente mais hors de portee est distinguee d'une absente")

    salat = tm.Temoin("Salat", "Salat", "Saint-Girons", "09", "z", "haute", "s", 0.0, 0.0)
    tm.rattacher([salat], segments, "EPSG:2154")
    verifier(salat.segment is not None and salat.par_le_nom,
             "mais un temoin dont la riviere est la est rattache par son nom")

    tm.transformer = vraie_projection

    # 3. Le fichier livre doit rester lisible et complet.
    liste = tm.charger()
    verifier(len(liste) >= 20, f"le fichier de temoins en compte {len(liste)}")
    verifier(all(t.cours_d_eau and t.commune and t.departement for t in liste),
             "chaque temoin porte un cours d'eau, une commune et un departement")
    verifier(all(t.lon is None for t in liste),
             "aucune coordonnee n'est ecrite de memoire : elles sont geocodees")


def cas_rejeu_fidele():
    """Un critere absent n'est pas un critere nul.

    L'export ecrivait 0.0 pour un critere non calculable. Or la moyenne
    ponderee IGNORE ces criteres et se renormalise sur les autres ; ecrit 0.0,
    le critere y entre avec la note la plus basse possible et tire la moyenne
    vers le bas. Sur le jeu de demonstration, dont l'anomalie geochimique n'est
    pas calculable faute de station, le score passait de 0,4053 a 0,2511 --
    trente-huit pour cent trop bas, pour un seuil de cible a 0,30. La carte du
    bureau, qui rejoue la ponderation de la meme facon pour ses curseurs,
    affichait donc des troncons au-dessus du seuil comme n'en etant pas.
    """
    print("\nRejeu d'une ponderation sur un export")

    from orpailleur import export, rejeu
    from orpailleur.scoring.model import CRITERIA

    poids = {c: 0.1 for c in CRITERIA}

    class _Seg:
        def __init__(self, index, scores):
            self.index = index
            self.chain_id = 0
            self.geometry = LineString([(0, 0), (100, 0)])
            self.length = 100.0
            self.props = {"nom": "le Ruisseau d essai"}
            total = model.aggregate(scores, poids)
            self.metrics = {"score": total, "scores": scores,
                            "piegeage": model.facteurs(scores, poids)["piegeage"],
                            "disponibilite": model.facteurs(scores, poids)["disponibilite"],
                            "explication": [], "lit_stagnant": False}


    # Un troncon dont deux criteres sont absents et un autre reellement nul.
    scores = {c: 0.6 for c in CRITERIA}
    scores["anomalie_geochimique"] = None
    scores["confluence"] = None
    scores["width_expansion"] = 0.0
    segs = [_Seg(0, scores)]

    feats = export.segments_to_features(segs, "EPSG:2154")
    props = feats[0]["properties"]
    verifier(props["s_anomalie_geochimique"] is None and props["s_confluence"] is None,
             "un critere absent est exporte `null`, pas 0.0")
    verifier(props["s_width_expansion"] == 0.0,
             "un critere reellement nul reste exporte 0.0")

    scores_relus = rejeu.sous_scores(props, poids)
    verifier(rejeu.sous_scores(props, poids) == scores,
             "la relecture retrouve exactement les sous-scores d'origine")
    verifier(abs(rejeu.rejouer(props, scores_relus, poids) - props["score"]) < 1e-4,
             "le rejeu reproduit le score exporte")

    # Un fichier ANCIEN, ou les absents ont ete ecrasés en 0.0 : l'information
    # reste recuperable, parce que les deux facteurs sont exportes separement.
    ancien = dict(props)
    for c in CRITERIA:
        if ancien["s_" + c] is None:
            ancien["s_" + c] = 0.0
    retrouves = rejeu.sous_scores(ancien, poids)
    verifier(abs(rejeu.rejouer(ancien, retrouves, poids) - ancien["score"]) < 1e-4,
             "un export anterieur reste rejouable : les absents sont retrouves")

    # Et le jeu livre doit rester rejouable a l'identique.
    donnees = json.loads(Path("front/data/demo.geojson").read_text(encoding="utf-8"))
    prep = rejeu.preparer(donnees)
    verifier(prep["irreproductibles"] == 0 and len(prep["troncons"]) == len(donnees["features"]),
             f"le jeu de demonstration se rejoue entierement ({len(prep['troncons'])} troncons)")


def cas_emporter():
    """Le fichier emporte sur le telephone dit la meme chose que l'analyse.

    Deux fenetres voisines se chevauchent toujours, et chacune decoupe la meme
    riviere avec son propre decalage : le meme troncon y figure deux fois, a
    quelques dizaines de metres pres. Emporte tel quel, le telephone proposerait
    deux fois le meme endroit, avec deux rangs differents. Et un affluent qui
    croise la riviere au meme point n'est PAS un doublon : c'est une confluence,
    precisement ce qu'on cherche.

    Le fichier doit aussi garder `null` pour un critere absent (voir
    cas_rejeu_fidele), y compris en relisant un export anterieur au correctif :
    les fenetres du Gard emportees demain datent de septembre.
    """
    print("\nEmporter une analyse sur le telephone")

    import tempfile
    from orpailleur import emporter, export
    from orpailleur.scoring.model import CRITERIA

    poids = {c: 0.1 for c in CRITERIA}
    atelier = Path(tempfile.mkdtemp())
    x0, y0 = 770_000.0, 6_330_000.0        # Lambert 93, dans le Gard

    class _Seg:
        def __init__(self, index, nom, geom, scores, **metriques):
            self.index, self.chain_id, self.geometry = index, 0, geom
            self.length, self.props = geom.length, {"nom": nom}
            deux = model.facteurs(scores, poids)
            self.metrics = {"score": model.aggregate(scores, poids), "scores": scores,
                            "piegeage": deux["piegeage"],
                            "disponibilite": deux["disponibilite"],
                            "explication": [], "lit_stagnant": False,
                            "largeur_estimee_m": 12.0, "largeur_vallee_m": 90.0,
                            "pente_locale": 0.004, "pente_amont": 0.011,
                            "altitude_m": 140.0 - index, "nature_du_lit": "Riviere",
                            "acces_m": 80.0, "acces_voie": "chemin", **metriques}

    def riviere(debut_m, nb, premier_index, scores_de=lambda i: {c: 0.6 for c in CRITERIA}):
        segs = []
        for i in range(nb):
            a, b = debut_m + 200 * i, debut_m + 200 * (i + 1)
            segs.append(_Seg(premier_index + i, "le Gardon d essai",
                             LineString([(x0 + a, y0), (x0 + b, y0)]), scores_de(i)))
        return segs

    # Fenetre A : 7 troncons de 0 a 1400 m. Fenetre B : decoupee avec 50 m de
    # decalage, de 850 a 1850 m, dont trois recouvrent A. Plus un affluent qui
    # croise A au milieu de son troisieme troncon.
    def scores_b(i):
        # Le quatrieme troncon de B est le premier qui ne recouvre pas A.
        s = {c: 0.6 for c in CRITERIA}
        if i == 3:
            s["anomalie_geochimique"] = None
            s["confluence"] = 0.0
        return s

    segs_a = riviere(0, 7, 0)
    segs_b = riviere(850, 5, 100, scores_b)
    segs_b.append(_Seg(200, "le Valat d essai",
                       LineString([(x0 + 500, y0 - 100), (x0 + 500, y0 + 100)]),
                       {c: 0.5 for c in CRITERIA}))
    bbox_a, bbox_b = (x0, y0 - 300, x0 + 1400, y0 + 300), (x0 + 850, y0 - 300, x0 + 1850, y0 + 300)
    export.write(atelier / "a.geojson", segs_a, "EPSG:2154", poids, bbox=bbox_a, threshold=0.30)
    export.write(atelier / "b.geojson", segs_b, "EPSG:2154", poids, bbox=bbox_b, threshold=0.30)

    # La fenetre A est vieillie : ses criteres absents ecrases en 0.0, comme
    # les exports anterieurs au correctif.
    ancien = json.loads((atelier / "a.geojson").read_text(encoding="utf-8"))
    for f in ancien["features"]:
        for c in CRITERIA:
            if f["properties"]["s_" + c] is None:
                f["properties"]["s_" + c] = 0.0
    (atelier / "a.geojson").write_text(json.dumps(ancien), encoding="utf-8")

    zones = atelier / "zones"
    bilan = emporter.emporter([atelier / "a.geojson", atelier / "b.geojson"],
                              "Gardons d'essai", dossier=zones)
    zone = json.loads(bilan["chemin"].read_text(encoding="utf-8"))

    verifier(zone["format"] == emporter.FORMAT and zone["nom"] == "Gardons d'essai",
             "le fichier porte son format et le nom de la zone")
    verifier(bilan["chemin"].name == "gardons-d-essai.json",
             "le nom de fichier est derive du nom de la zone, sans accent ni apostrophe")
    verifier(bilan["troncons"] == 10 and bilan["doublons"] == 3,
             f"7 + 5 + 1 troncons, dont 3 en double entre les fenetres -> "
             f"{bilan['troncons']} emportes, {bilan['doublons']} fusionnes")
    noms = sorted({t["nom"] for t in zone["troncons"]})
    verifier(noms == ["le Gardon d essai", "le Valat d essai"],
             "l'affluent qui croise la riviere n'est pas pris pour un doublon")
    verifier(bilan["irreproductibles"] == 0,
             "aucun troncon ecarte : les deux fenetres se relisent entierement")

    attendus = {"id", "nom", "score", "piegeage", "disponibilite", "intrados", "largeur",
                "largeur_vallee", "pente", "pente_amont", "sinuosite", "rayon", "altitude",
                "nature", "stagnant", "acces", "acces_voie", "confluence_m", "indice_amont",
                "indice_detail", "indice_km", "arsenic_station", "arsenic_km", "s", "pts"}
    verifier(all(set(t) == attendus for t in zone["troncons"]),
             "chaque troncon porte exactement les champs que l'application lit")
    # L'altitude vaut 140 - index d'origine : elle dit de quelle fenetre vient
    # chaque troncon, puisque les identifiants sont renumerotes a la fusion.
    altitudes = sorted(t["altitude"] for t in zone["troncons"])
    verifier(altitudes == [-60.0, 36.0, 37.0] + [float(v) for v in range(134, 141)],
             "les trois troncons de B qui recouvrent A sont ceux ecartes, A est entier")
    verifier([t["id"] for t in zone["troncons"]] == list(range(10)),
             "les identifiants sont renumerotes sans trou : chaque analyse repart de zero")
    quatrieme_b = next(t for t in zone["troncons"] if t["altitude"] == 37.0)
    verifier(quatrieme_b["s"]["anomalie_geochimique"] is None and quatrieme_b["s"]["confluence"] == 0.0,
             "un critere absent reste `null` dans le fichier emporte, un critere nul reste 0.0")
    premier_a = next(t for t in zone["troncons"] if t["altitude"] == 140.0)
    verifier(premier_a["largeur"] == 12.0 and premier_a["pente"] == 0.004
             and premier_a["altitude"] == 140.0 and premier_a["acces_voie"] == "chemin",
             "les faits du troncon (largeur, pente, altitude, acces) sont recopies")
    verifier(all(len(str(c).split(".")[-1]) <= 5 for t in zone["troncons"] for p in t["pts"] for c in p),
             "les coordonnees sont arrondies a cinq decimales")
    verifier(zone["emprise"] is not None and zone["emprise"][2] >= bbox_b[2] - 1,
             "l'emprise emportee est l'union des emprises des fenetres")

    index = json.loads((zones / "index.json").read_text(encoding="utf-8"))
    emporter.emporter([atelier / "b.geojson"], "Gardons d'essai", dossier=zones)
    index2 = json.loads((zones / "index.json").read_text(encoding="utf-8"))
    verifier(len(index) == 1 and len(index2) == 1 and index2[0]["fichier"] == "gardons-d-essai.json",
             "index.json recense la zone une seule fois, meme reemportee")
    emporter.emporter([atelier / "b.geojson"], "Ailleurs", sortie=atelier / "ailleurs.json",
                      dossier=zones)
    verifier(len(json.loads((zones / "index.json").read_text(encoding="utf-8"))) == 1,
             "un fichier ecrit hors du dossier des zones n'entre pas dans l'index")

    # Le jeu livre, pour mesurer ce qu'on gagne.
    bilan_demo = emporter.emporter(["front/data/demo.geojson"], "Demo", dossier=zones)
    facteur = bilan_demo["octets_entree"] / bilan_demo["octets_sortie"]
    # Le jeu livre est deja arrondi et depouille : le gain y est modeste. Sur une
    # fenetre reelle (coordonnees a quinze decimales, explications), il est
    # plus grand ; ce qui compte ici est que rien ne grossisse.
    verifier(facteur >= 1.8 and bilan_demo["troncons"] == 43,
             f"le jeu de demonstration emporte pese {facteur:.1f} fois moins "
             f"({bilan_demo['octets_sortie']} octets pour 43 troncons)")


def cas_rejeu_de_ponderation():
    """Rejouer une ponderation ne doit rien recalculer, et rien inventer.

    Une passe complete sur les temoins demande pres de deux heures, presque
    toutes passees a attendre des services publics. A ce prix, on teste deux
    idees par jour. Or les sous-scores ne dependent pas des poids : ils sont
    deja dans les fenetres exportees, et rejouer est de l'arithmetique.

    Le risque du raccourci est de comparer un groupe de temoins a la fenetre
    d'un autre groupe -- le rapprochement se fait par numero de fichier. On
    verifie donc que l'emprise du fichier est bien celle du groupe, et qu'une
    fenetre etrangere est REFUSEE plutot que silencieusement acceptee.
    """
    print("\nRejeu d'une ponderation sur les fenetres deja calculees")

    import tempfile
    from orpailleur import export, rejeu, terrain
    from orpailleur.config import Config
    from orpailleur.geo import transformer
    from orpailleur.scoring.model import CRITERIA

    cfg = Config.load(None)
    tr = transformer("EPSG:4326", "EPSG:2154")
    atelier = Path(tempfile.mkdtemp())

    entetes = "nom,cours_d_eau,commune,departement,nature,fiabilite,source,lon,lat"
    rangees = [entetes]
    for nom, lon, lat in (("le Salat", 1.15, 42.98), ("l Arize", 1.36, 43.07)):
        for k in range(2):
            rangees.append(f"essai {k},{nom},X,09,o,haute,essai,"
                           f"{lon + 0.004 * k:.5f},{lat:.5f}")
    csv = atelier / "temoins.csv"
    csv.write_text("\n".join(rangees) + "\n", encoding="utf-8")

    liste = tm.charger(csv)
    groupes = terrain.grouper(liste)
    groupes.sort(key=len, reverse=True)
    verifier(len(groupes) == 2, f"deux rivieres eloignees font deux fenetres ({len(groupes)})")

    class _Seg:
        def __init__(self, i, nom, geom, scores):
            self.index, self.chain_id, self.geometry = i, 0, geom
            self.length, self.props = 200.0, {"nom": nom}
            deux = model.facteurs(scores, cfg.weights)
            self.metrics = {"score": model.aggregate(scores, cfg.weights),
                            "scores": scores, "piegeage": deux["piegeage"],
                            "disponibilite": deux["disponibilite"],
                            "explication": [], "lit_stagnant": False}

    dossier = atelier / "fenetres"
    for rang, groupe in enumerate(groupes, 1):
        bbox, nom, lat = terrain.emprise(groupe), groupe[0].cours_d_eau, groupe[0].lat
        segs = []
        for i in range(20):
            bornes = [bbox[0] + (bbox[2] - bbox[0]) * k / 20.0 for k in (i, i + 1)]
            scores = {c: 0.30 for c in CRITERIA}
            scores["confluence"] = i / 19.0
            scores["slope_break"] = 1.0 - i / 19.0
            scores["anomalie_geochimique"] = None          # absent, comme en vrai
            segs.append(_Seg(i, nom, LineString([tr.transform(b, lat) for b in bornes]),
                             scores))
        export.write(dossier / f"terrain-{rang:02d}.geojson", segs, "EPSG:2154",
                     cfg.weights, bbox=bbox, threshold=0.30)

    def mediane_de(poids):
        for t in liste:
            t.segment, t.rang, t.note, t.echec = None, None, None, None
        chemin = rejeu.executer(cfg, dossier, atelier / "r.txt",
                                [("ESSAI", poids)], fichier_temoins=csv)
        return chemin.read_text(encoding="utf-8")

    reference = mediane_de(dict(cfg.weights))
    verifier("2/2 fenetre(s) relues" in reference,
             "les deux fenetres sont relues sans aucun appel reseau")
    verifier("4 temoin(s) rattache(s) sur 2 cours d'eau" in reference,
             "les quatre temoins se rattachent a leur riviere")
    verifier("Test des signes" in reference and "le p qui compte" in reference,
             "le rapport porte le test des signes et la lecture par region")

    variante = mediane_de({**cfg.weights, "confluence": 0.60})
    extraire = lambda t: [l for l in t.split("\n") if "Rang median par cours" in l][0]
    verifier(extraire(reference) != extraire(variante),
             "changer un poids deplace bien les rangs")

    # « cours d'eau sans nom » est une ETIQUETTE d'affichage, pas un nom. Relue
    # telle quelle, elle empechait le repli par la distance -- reserve aux
    # troncons anonymes -- et trois temoins rattaches par la passe complete
    # disparaissaient silencieusement du rejeu.
    from orpailleur import export
    from orpailleur.geo import reproject
    from shapely.geometry import shape

    class _Anonyme:
        def __init__(self, i, nom, dx, x, y):
            self.index, self.chain_id, self.length = i, 0, 1000.0
            self.geometry = LineString([(x + dx, y - 500), (x + dx, y + 500)])
            self.props = {"nom": nom}
            sc = {c: 0.5 for c in CRITERIA}
            d = model.facteurs(sc, cfg.weights)
            self.metrics = {"score": model.aggregate(sc, cfg.weights), "scores": sc,
                            "piegeage": d["piegeage"], "disponibilite": d["disponibilite"],
                            "explication": [], "lit_stagnant": False}

    from orpailleur.geo import transformer as _tr
    x, y = _tr("EPSG:4326", "EPSG:2154").transform(1.20, 45.48)
    anonymes = [_Anonyme(0, None, 100, x, y), _Anonyme(1, "le Ruisseau nomme", 900, x, y)]
    feats = export.segments_to_features(anonymes, "EPSG:2154")
    verifier(feats[0]["properties"]["nom"] == export.SANS_NOM,
             "l'export etiquette un troncon anonyme pour l'affichage")

    class _Relu:
        def __init__(self, f):
            self.geometry = reproject(shape(f["geometry"]), "EPSG:4326", "EPSG:2154")
            props = f["properties"]
            if props.get("nom") == export.SANS_NOM:
                props = {**props, "nom": None}
            self.props, self.metrics = props, {"score": props["score"]}

    egare = tm.Temoin("t", "Allier", "X", "03", "o", "haute", "s", 1.20, 45.48)
    tm.rattacher([egare], [_Relu(f) for f in feats], "EPSG:2154")
    verifier(egare.segment is not None,
             "relue, l'etiquette redevient une absence de nom et le repli fonctionne")

    # Une fenetre etrangere doit etre refusee, pas acceptee en silence.
    intrus = json.loads((dossier / "terrain-01.geojson").read_text(encoding="utf-8"))
    intrus["metadata"]["emprise"] = [0.0, 0.0, 0.1, 0.1]
    (dossier / "terrain-01.geojson").write_text(json.dumps(intrus), encoding="utf-8")
    for t in liste:
        t.segment, t.rang, t.note, t.echec = None, None, None, None
    refus = rejeu.executer(cfg, dossier, atelier / "r2.txt",
                           [("ESSAI", dict(cfg.weights))],
                           fichier_temoins=csv).read_text(encoding="utf-8")
    verifier("1/2 fenetre(s) relues" in refus and "ne correspond pas a ce groupe" in refus,
             "une fenetre dont l'emprise ne correspond pas est refusee, non subie")


def _banc_synthetique(rivieres, profil, extras=None, pas=20):
    """Fenetres fabriquees de toutes pieces, pour eprouver le rejeu sans reseau.

    `profil(i, bornes, lon_temoin)` decide des sous-scores du i-eme troncon :
    c'est lui qui fabrique le signal qu'on veut voir retrouve.
    """
    import tempfile
    from orpailleur import export, terrain
    from orpailleur.config import Config
    from orpailleur.geo import transformer

    cfg = Config.load(None)
    tr = transformer("EPSG:4326", "EPSG:2154")
    atelier = Path(tempfile.mkdtemp())

    rangees = ["nom,cours_d_eau,commune,departement,nature,fiabilite,source,lon,lat"]
    for nom, lon, lat, dep in rivieres:
        rangees.append(f"t,{nom},X,{dep},o,haute,essai,{lon:.5f},{lat:.5f}")
    csv = atelier / "temoins.csv"
    csv.write_text("\n".join(rangees) + "\n", encoding="utf-8")

    liste = tm.charger(csv)
    groupes = terrain.grouper(liste)
    groupes.sort(key=len, reverse=True)

    class _Seg:
        def __init__(self, i, nom, geom, scores):
            self.index, self.chain_id, self.geometry = i, 0, geom
            self.length, self.props = 200.0, {"nom": nom}
            deux = model.facteurs(scores, cfg.weights)
            self.metrics = {"score": model.aggregate(scores, cfg.weights),
                            "scores": scores, "piegeage": deux["piegeage"],
                            "disponibilite": deux["disponibilite"],
                            "explication": [], "lit_stagnant": False}

    dossier = atelier / "fenetres"
    for rang, groupe in enumerate(groupes, 1):
        bbox, nom, lat = terrain.emprise(groupe), groupe[0].cours_d_eau, groupe[0].lat
        segs = []
        for i in range(pas):
            bornes = [bbox[0] + (bbox[2] - bbox[0]) * k / float(pas) for k in (i, i + 1)]
            seg = _Seg(i, nom, LineString([tr.transform(b, lat) for b in bornes]),
                       profil(i, bornes, groupe[0].lon))
            if extras:
                seg.metrics.update(extras(i, bornes, groupe[0].lon))
            segs.append(seg)
        export.write(dossier / f"terrain-{rang:02d}.geojson", segs, "EPSG:2154",
                     cfg.weights, bbox=bbox, threshold=0.30)
    return cfg, csv, dossier, atelier, liste


def cas_ablation_attribue():
    """L'ablation doit designer le critere qui porte reellement le classement.

    Ameliorer le modele en le jugeant sur les memes temoins conduit droit au
    sur-apprentissage. L'ablation echappe en partie au piege : elle n'elit pas
    une ponderation, elle attribue. « Quel indice porte le signal » oriente
    l'investissement -- d'autres traceurs geochimiques si c'est l'arsenic
    mesure, un meilleur inventaire si ce sont les gites deduits.

    Encore faut-il que la table designe le bon. On fabrique donc un cas ou la
    reponse est connue d'avance : tout est plat sauf l'arsenic, qui culmine
    exactement la ou se trouve chaque temoin.
    """
    print("\nAblation : quel critere porte le signal")

    from orpailleur import rejeu
    from orpailleur.scoring.model import CRITERIA

    def profil(i, bornes, lon_temoin):
        scores = {c: 0.50 for c in CRITERIA}
        scores["anomalie_geochimique"] = 1.0 if bornes[0] <= lon_temoin <= bornes[1] else 0.05
        return scores

    cfg, csv, dossier, atelier, liste = _banc_synthetique(
        [("le Salat", 1.15, 42.98, "09"), ("l Arize", 1.36, 43.07, "09"),
         ("le Galeizon", 3.95, 44.20, "30"), ("la Ceze", 4.20, 44.32, "30")], profil)

    texte = rejeu.executer(cfg, dossier, atelier / "abl.txt", [],
                           fichier_temoins=csv, ablation=True).read_text(encoding="utf-8")
    deltas = {}
    for ligne in texte.split("\n"):
        morceaux = ligne.split()
        if len(morceaux) == 6 and morceaux[0] in CRITERIA:
            deltas[morceaux[0]] = float(morceaux[3])

    verifier(len(deltas) == len([c for c in CRITERIA if cfg.weights.get(c, 0) > 0]),
             f"chaque critere pondere est ablate ({len(deltas)} lignes)")
    pire = min(deltas, key=deltas.get)
    verifier(pire == "anomalie_geochimique",
             f"le critere porteur est designe : « {pire} » ({deltas.get(pire):+.3f})")
    verifier(deltas["anomalie_geochimique"] < -0.3,
             "retirer le critere porteur ramene le classement pres du hasard")
    autres = [v for c, v in deltas.items() if c != "anomalie_geochimique"]
    verifier(all(abs(v) < 1e-9 for v in autres),
             "aucun critere muet n'est accuse a tort")

    # Deux regions dans le lot : la lecture severe doit les compter a part.
    verifier(any("2/2" in l for l in texte.split("\n") if "(reference)" in l),
             "les deux regions sont comptees separement")


def cas_controle_accessibilite():
    """Une explication concurrente doit pouvoir etre mise a l'epreuve.

    Les temoins sont des sites d'orpaillage DE LOISIR : on y accede a pied, on
    y tient debout dans l'eau. Ils sont donc biaises vers les troncons
    accessibles et a pente douce -- et l'ablation designe justement
    `low_gradient` comme le critere qui porte le classement. Le modele
    pourrait predire ou l'on prospecte plutot que ou l'on trouve.

    Le champ de controle « acces » classe les temoins sur la seule proximite
    d'une voie, qui n'entre dans aucun score. Encore faut-il qu'il sache
    reconnaitre un biais : on lui en plante un, puis son contraire.
    """
    print("\nControle : le succes s'explique-t-il par l'accessibilite ?")

    from orpailleur import rejeu
    from orpailleur.scoring.model import CRITERIA

    rivieres = [("le Salat", 1.15, 42.98, "09"), ("l Arize", 1.36, 43.07, "09"),
                ("le Galeizon", 3.95, 44.20, "30"), ("la Ceze", 4.20, 44.32, "30")]
    profil = lambda i, bornes, lon: {c: 0.5 for c in CRITERIA}

    def mediane_acces(acces_du_temoin):
        extras = lambda i, bornes, lon: {
            "acces_m": acces_du_temoin if bornes[0] <= lon <= bornes[1] else 200 + i * 60}
        cfg, csv, dossier, atelier, liste = _banc_synthetique(rivieres, profil, extras)
        for t in liste:
            t.segment = t.rang = t.note = t.echec = None
        texte = rejeu.executer(cfg, dossier, atelier / "c.txt", [], champ="acces",
                               fichier_temoins=csv).read_text(encoding="utf-8")
        ligne = [l for l in texte.split("\n") if "Rang median par cours" in l][0]
        return float(ligne.split()[5]), texte

    proche, texte = mediane_acces(20)
    loin, _ = mediane_acces(5000)
    moyen, _ = mediane_acces(800)

    verifier("Champ de CONTROLE" in texte,
             "le rapport signale qu'il ne mesure pas la qualite du modele")
    verifier(proche > 0.9, f"un temoin sur le troncon le plus accessible ressort a {proche:.3f}")
    verifier(loin < 0.1, f"sur le moins accessible, a {loin:.3f}")
    verifier(0.3 < moyen < 0.7, f"sur un troncon quelconque, au hasard ({moyen:.3f})")


def cas_modele_contre_variable_brute():
    """Le modele apporte-t-il quelque chose par-dessus une variable brute ?

    Les controles ont montre que la pente locale SEULE classe les temoins mieux
    (0,828) que le modele entier (0,761), et que l'accessibilite seule fait
    presque aussi bien (0,744). Reste a savoir, temoin par temoin, si les dix
    autres criteres ajoutent ou retranchent.

    L'appariement -- ne comparer un temoin qu'aux troncons aussi plats et aussi
    accessibles que lui -- echoue justement la ou il faudrait : un temoin situe
    a l'extreme des deux variables n'a aucun comparable et se trouve ecarte, or
    c'est le cas de beaucoup de sites de loisir. La comparaison appariee du MEME
    temoin sous deux classements ne perd personne.

    Deux bancs dont la reponse est connue : un score qui n'est QUE de la pente
    ne doit rien gagner, un score portant un signal independant doit gagner.
    """
    print("\nLe modele contre une variable brute")

    from orpailleur import rejeu
    from orpailleur.scoring.model import CRITERIA

    rivieres = [("le Salat", 1.15, 42.98, "09"), ("l Arize", 1.36, 43.07, "09"),
                ("le Galeizon", 3.95, 44.20, "30"), ("la Ceze", 4.20, 44.32, "30")]

    def bancs(signal, pas=120):
        def pente_de(i):
            return 0.001 + 0.05 * (i / pas)

        def profil(i, bornes, lon):
            sur = bornes[0] <= lon <= bornes[1]
            scores = {c: 0.30 for c in CRITERIA}
            scores["low_gradient"] = max(0.0, 1.0 - 20 * (0.002 if sur else pente_de(i)))
            if signal == "or":
                scores["anomalie_geochimique"] = 1.0 if sur else 0.05
            return scores

        def extras(i, bornes, lon):
            sur = bornes[0] <= lon <= bornes[1]
            return {"pente_locale": 0.002 if sur else pente_de(i), "acces_m": 100 + i}

        return _banc_synthetique(rivieres, profil, extras, pas=pas)

    def opposer(signal):
        cfg, csv, dossier, atelier, liste = bancs(signal)
        for t in liste:
            t.segment = t.rang = t.note = t.echec = None
        texte = rejeu.executer(cfg, dossier, atelier / "c.txt", [],
                               fichier_temoins=csv,
                               contre="pente_locale").read_text(encoding="utf-8")
        ecart = [l for l in texte.split("\n") if "Ecart median par cours" in l][0]
        gagne = [l for l in texte.split("\n") if "l'emporte sur" in l][0]
        return float(ecart.split()[5]), int(gagne.split()[4].split("/")[0])

    ecart_plat, gagne_plat = opposer("pente")
    verifier(abs(ecart_plat) < 0.005 and gagne_plat == 0,
             f"un score qui n'est que de la pente ne gagne rien ({ecart_plat:+.3f}, "
             f"{gagne_plat}/4 rivieres)")

    ecart_or, gagne_or = opposer("or")
    verifier(ecart_or > 0.01 and gagne_or == 4,
             f"un score portant un signal independant gagne ({ecart_or:+.3f}, "
             f"{gagne_or}/4 rivieres)")


def cas_fenetres_de_validation():
    """Un groupe trop etale est scinde, jamais recadre.

    Les emprises de validation sont derivees des temoins : chaque groupe de
    temoins voisins definit une fenetre. Une premiere version recadrait sur le
    milieu les groupes trop longs pour tenir dans une fenetre calculable -- ce
    qui laissait dehors les temoins des extremites, qui manquaient au compte
    sans que rien ne le signale. C'est la faute que ce projet a deja commise
    trois fois sous d'autres formes : perdre en silence.
    """
    print("\nFenetres de validation sur le terrain")

    def temoin(nom, lon, lat):
        return tm.Temoin(nom, "Ariege", nom, "09", "o", "moyenne", "s", lon, lat)

    # Quatre communes echelonnees sur une riviere, espacees de ~7 km : chainees
    # par le regroupement, mais trop etendues pour une seule fenetre.
    chaine = [temoin("A", 1.60, 43.05), temoin("B", 1.66, 43.10),
              temoin("C", 1.72, 43.15), temoin("D", 1.78, 43.20)]
    isole = temoin("Z", 7.79, 48.66)

    groupes = terrain.grouper(chaine + [isole])
    conserves = sum(len(g) for g in groupes)
    verifier(conserves == 5,
             f"aucun temoin perdu au decoupage ({conserves} sur 5)")
    verifier(len(groupes) >= 3, f"la chaine est scindee ({len(groupes)} fenetres)")

    for groupe in groupes:
        bbox = terrain.emprise(groupe)
        cote_km = max((bbox[2] - bbox[0]) * 81, (bbox[3] - bbox[1]) * 111)
        verifier(cote_km < 30,
                 f"la fenetre de {len(groupe)} temoin(s) reste calculable "
                 f"({cote_km:.0f} km)")

    verifier(all(t.lon is None for t in tm.charger()),
             "le fichier livre n'a toujours aucune coordonnee ecrite a la main")


def main() -> int:
    print("=" * 64)
    print("NON-REGRESSION — pannes constatees sur donnees reelles")
    print("=" * 64)
    for cas in (cas_geometries_3d, cas_assemblage_resistant, cas_natures_conservees,
                cas_troncons_fictifs, cas_largeurs, cas_lithologie_non_diluee,
                cas_contexte_amont, cas_classement_lithologique,
                cas_largeur_des_plans_deau, cas_geochimie,
                cas_critere_absent_nest_pas_nul,
                cas_bassin_reel_plutot_que_demi_disque,
                cas_temoins_orpaillage, cas_rejeu_fidele, cas_emporter,
                cas_rejeu_de_ponderation, cas_ablation_attribue,
                cas_controle_accessibilite,
                cas_modele_contre_variable_brute,
                cas_fenetres_de_validation):
        cas()

    print("\n" + "=" * 64)
    if ECHECS:
        print(f"{len(ECHECS)} echec(s) :")
        for libelle in ECHECS:
            print(f"  - {libelle}")
        return 1
    print("Tous les cas passent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
