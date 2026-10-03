"""Chaine de traitement complete : donnees brutes -> troncons scores.

Ordre impose par les dependances :
  1. reseau hydrographique et projection metrique ;
  2. altitude des extremites -> orientation de l'ecoulement (sans quoi "amont"
     et "aval" n'ont pas de sens et tout le reste s'effondre) ;
  3. cumul amont -> chainage -> segmentation ;
  4. profils en long par brin ;
  5. geologie et criteres derives ;
  6. agregation et classement.
"""

from __future__ import annotations

import logging
import math
from typing import Any

from shapely.geometry import MultiLineString, Point, Polygon, box
from shapely.strtree import STRtree

from .geo import bbox_elargie, bbox_to, feature, reproject
from .geom import confinement as conf_mod
from .geom import morphometry as morpho
from .geom import network as net_mod
from .geom import profile as prof_mod
from .geom import segmentation as seg_mod
from .scoring import criteria, model
from .sources import bassins as bassins_src
from .sources import geochimie as geochimie_src
from .sources import geology as geo_src
from .sources import acces as acces_src
from .sources import gites as gites_src
from .sources import hydro as hydro_src
from .sources.hydro import _parse_width
from .sources import surfaces as surf_src
from .sources.elevation import ElevationClient

log = logging.getLogger(__name__)

_NOMS_INDICE = {
    "mine_or": "ancienne mine aurifere",
    "gite_or": "gite aurifere recense",
    "mine_autre": "ancienne mine (autre substance)",
    "gite_autre": "gite recense (autre substance)",
    "source_forte": "lithologie favorable",
    "source_moderee": "lithologie moderement favorable",
    "placer": "materiau de placer",
}

# Indices lus sur la carte regionale, au-dela du reseau acquis : on les nomme
# distinctement pour que la fiche d'une cible ne fasse jamais passer une
# deduction regionale pour une observation locale.
_NOMS_INDICE.update({
    "contexte_" + classe: "amont regional : " + nom
    for classe, nom in list(_NOMS_INDICE.items())
})


def run(cfg, bbox_wgs84, *, with_geology: bool = True, with_elevation: bool = True) -> dict[str, Any]:
    projected = cfg.get("crs.projected", "EPSG:2154")
    geographic = cfg.get("crs.geographic", "EPSG:4326")
    seg_len = float(cfg.get("segmentation.segment_length_m", 200))
    step = float(cfg.get("segmentation.profile_sampling_m", 25))
    sinu_win = float(cfg.get("segmentation.sinuosity_window_m", 600))
    slope_win = float(cfg.get("segmentation.slope_window_m", 400))
    snap = float(cfg.get("segmentation.node_snap_m", 2.0))
    marge = float(cfg.get("segmentation.marge_amont_m", 6000))
    marge_contexte = float(cfg.get("segmentation.marge_contexte_m", 30000))
    rayon_contexte = float(cfg.get("segmentation.rayon_contexte_m", 20000))

    # Emprise elargie : la source primaire d'un troncon est presque toujours
    # hors de la fenetre demandee, puisqu'elle est en amont. Tout est acquis
    # large, seuls les troncons de la fenetre sont scores et rendus.
    bbox_large = bbox_elargie(bbox_wgs84, marge, projected)
    interet = box(*bbox_to(bbox_wgs84, geographic, projected))

    # Emprise de contexte. Le reseau hydrographique coute trop cher pour etre
    # acquis sur des dizaines de kilometres, mais la lithographie au millionieme
    # et les gites sont legers : on les prend beaucoup plus large, pour pouvoir
    # dire de quel socle descend un cours d'eau qui entre dans la fenetre deja
    # forme. Sans cela un fleuve est juge sur les six derniers kilometres de son
    # bassin, ce qui revient a le declarer sterile faute de l'avoir regarde.
    bbox_contexte = bbox_elargie(bbox_wgs84, max(marge, marge_contexte), projected)
    if marge > 0:
        log.info("Emprise elargie de %.0f m pour capter les bassins amont.", marge)

    # 1. Reseau -------------------------------------------------------------
    log.info("Acquisition du reseau hydrographique...")
    raw = hydro_src.fetch_network(cfg, bbox_large)
    if not raw:
        raise RuntimeError("Aucun cours d'eau trouve sur cette emprise.")
    feats = hydro_src.explode_to_projected(raw, geographic, projected)
    network = net_mod.build(feats, snap_m=snap)

    # 2. Orientation de l'ecoulement ---------------------------------------
    elevation = ElevationClient(cfg) if with_elevation else None
    if elevation:
        log.info("Altitude des extremites (%d troncons)...", len(network.edges))
        network.orient_by_elevation(_endpoint_elevations(network, elevation, projected))
        log.info("%s", elevation.bilan())
    else:
        log.warning("Altimetrie desactivee : orientation laissee au sens de numerisation.")

    # 3. Cumul amont, chainage, segmentation --------------------------------
    accumulation = network.upstream_length()
    chains, segments = seg_mod.segment_network(network, accumulation, seg_len)
    if not segments:
        raise RuntimeError("La segmentation n'a produit aucun troncon.")

    # 4. Profils en long ----------------------------------------------------
    # Un brin entierement hors de la fenetre ne sert qu'a la topologie amont :
    # inutile d'interroger le service altimetrique pour lui.
    utiles = {cid for cid, chain in enumerate(chains) if chain.geometry.intersects(interet)}
    profiles: dict[int, prof_mod.LongProfile] = {}
    if elevation:
        log.info("Profils en long sur %d brins (%d hors fenetre ignores)...",
                 len(utiles), len(chains) - len(utiles))
        for cid in sorted(utiles):
            distances, zs = elevation.profile_along(chains[cid].geometry, projected, step)
            profiles[cid] = prof_mod.LongProfile(distances, zs)
        log.info("%s", elevation.bilan())

    # 5. Geologie -----------------------------------------------------------
    formations = geo_src.GeologyLayer([], [], [])
    faults = geo_src.FaultLayer([])
    occurrences = gites_src.OccurrenceLayer([], [], [])
    geochimie = geochimie_src.GeochimieLayer([], [], [])
    bassins = bassins_src.BassinsLayer([], [])
    if with_geology:
        log.info("Acquisition de la geologie BRGM...")
        formations = geo_src.fetch_formations(cfg, bbox_contexte, projected)
        # Les accidents tectoniques ne comptent qu'au contact du lit : les
        # prendre sur l'emprise de contexte saturerait le plafond de features
        # avec des failles lointaines, au risque de perdre les proches.
        faults = geo_src.fetch_faults(cfg, bbox_large, projected)
        log.info("Acquisition des gites et anciennes mines...")
        occurrences = gites_src.fetch(cfg, bbox_contexte, projected)
        # Emprise de CONTEXTE, et non celle du reseau. J'avais retreci cette
        # requete en raisonnant sur le rattachement : une analyse ne sert qu'a
        # trois cents metres d'une arete, donc tout le reste est jete. C'est
        # vrai du rattachement, et faux du FOND. Le fond regional est une
        # mediane, et une mediane sur trois stations n'est pas une statistique
        # mais un tirage : le controle a vu Saint-Yrieix passer de 13,2 mg/kg
        # sur 29 stations a 5,0 -- le plancher -- sur 3. Un fond effondre rend
        # anomal tout sediment ordinaire. La meme requete sert deux usages
        # d'echelles differentes, et c'est la plus large qui commande.
        log.info("Acquisition de la geochimie des sediments...")
        geochimie = geochimie_src.fetch(cfg, bbox_contexte, projected)
        log.info("Acquisition des bassins versants topographiques...")
        bassins = bassins_src.fetch(cfg, bbox_contexte, projected)

    log.info("Acquisition des surfaces en eau...")
    surfaces = surf_src.fetch(cfg, bbox_large, projected)

    # Le reseau routier n'a pas besoin de la marge amont : seule compte la voie
    # la plus proche des cibles, donc une marge modeste autour de la fenetre.
    bbox_acces = bbox_elargie(bbox_wgs84, float(cfg.get("sources.acces.marge_m", 2500)), projected)
    log.info("Acquisition du reseau d'acces...")
    routes = acces_src.fetch(cfg, bbox_acces, projected)

    anomalies, rattachement = _propager_geochimie(
        network, geochimie,
        float(cfg.get("sources.geochimie.rayon_rattachement_m", 300)),
        float(cfg.get("scoring.decay.upstream_source_m", 25000)))

    rayon = float(cfg.get("sources.occurrences.rayon_versant_m", 2000))
    edge_classes = _edge_classes(network, formations, occurrences, rayon)
    n_contexte = _greffer_contexte(network, edge_classes, formations, occurrences,
                                   bbox_to(bbox_large, geographic, projected),
                                   rayon_contexte, bassins,
                                   box(*bbox_to(bbox_contexte, geographic, projected)))
    confluences = _confluence_positions(
        network, chains, accumulation, edge_classes,
        float(cfg.get("scoring.decay.upstream_source_m", 15000)))

    # 6. Metriques et score par troncon -------------------------------------
    weights = cfg.weights
    decay = cfg.section("scoring.decay")
    upstream_scale = float(decay.get("upstream_source_m", 25000))
    exposant_dilution = float(cfg.get("scoring.exposant_dilution", 0.5))
    penalite_stagnant = float(cfg.get("scoring.penalite_lit_stagnant", 0.15))
    upstream_cache: dict = {}

    # Largeur de chaque troncon, mesuree si la couche des surfaces en eau la
    # porte, estimee sinon. Calculee une fois pour toutes : quatre criteres en
    # dependent, et les faire diverger serait une source d'incoherence.
    largeur_troncon, nature_lit = _mesurer_largeurs(segments, chains, surfaces, accumulation)

    # Largeurs de tous les troncons, y compris hors fenetre : l'elargissement
    # se mesure par rapport a l'amont, qui deborde souvent de la fenetre.
    largeurs = _largeurs_par_brin(segments, largeur_troncon)

    retenus = [s for s in segments if s.geometry.intersects(interet)]
    log.info("Scoring de %d troncons dans la fenetre (%d hors fenetre servent la topologie).",
             len(retenus), len(segments) - len(retenus))

    confinements = {}
    if elevation and cfg.get("segmentation.sections_en_travers", True):
        confinements = _mesurer_encaissement(
            retenus, chains, profiles, largeur_troncon, elevation, projected)

    for seg in retenus:
        _score_segment(
            seg, network, chains, profiles, accumulation, confluences,
            formations, faults, occurrences, edge_classes, upstream_cache,
            largeurs, largeur_troncon, nature_lit, routes, confinements,
            weights, decay, upstream_scale, exposant_dilution,
            sinu_win, slope_win, projected, penalite_stagnant, anomalies,
        )

    model.rank(retenus, float(cfg.get("scoring.target_threshold", 0.55)))
    return {
        "segments": retenus,
        "network": network,
        "chains": chains,
        "n_segments_total": len(segments),
        "n_formations": len(formations),
        "n_faults": len(faults),
        "occurrences": occurrences,
        "n_occurrences": len(occurrences),
        "n_occurrences_or": occurrences.nb_aurifere,
        "n_bassins": len(bassins),
        "n_analyses_geochimie": len(geochimie),
        "n_analyses_brutes": geochimie.n_analyses,
        "fond_geochimique": geochimie.fond,
        "n_aretes_anomalie": len(anomalies),
        "rattachement_geochimie": rattachement,
        "n_tetes": len(network.tetes()),
        "n_contexte": n_contexte,
        "n_surfaces_eau": len(surfaces),
        "n_troncons_acces": len(routes),
        "projected_crs": projected,
    }


# --------------------------------------------------------------------------- #
# Etapes internes
# --------------------------------------------------------------------------- #

def _endpoint_elevations(network, elevation: ElevationClient, projected: str):
    """Altitude des deux extremites de chaque arete, en un minimum d'appels."""
    from .geo import transformer

    tr = transformer(projected, "EPSG:4326")
    points, owners = [], []
    for edge in network.edges:
        coords = list(edge.geometry.coords)
        for pos, xy in (("from", coords[0]), ("to", coords[-1])):
            points.append(tr.transform(xy[0], xy[1]))
            owners.append((edge.index, pos))

    zs = elevation.elevations(points)
    out: dict[int, list[float | None]] = {e.index: [None, None] for e in network.edges}
    for (idx, pos), z in zip(owners, zs):
        out[idx][0 if pos == "from" else 1] = z
    return {k: (v[0], v[1]) for k, v in out.items()}


def _mesurer_encaissement(segments, chains, profiles, largeur_troncon,
                          elevation, projected) -> dict[int, float | None]:
    """Largeur du fond de vallee pour chaque troncon.

    Tous les sondages sont rassembles en une seule demande : le service
    altimetrique se paie a l'appel, pas au point, et dix sections isolees
    couteraient dix fois plus qu'un lot unique.
    """
    from .geo import transformer

    tr = transformer(projected, "EPSG:4326")
    demandes: list[tuple[float, float]] = []
    reperes: list[tuple[int, int]] = []   # (troncon, rang du point)

    for seg in segments:
        chain = chains.get(seg.chain_id) if isinstance(chains, dict) else chains[seg.chain_id]
        points = conf_mod.points_de_section(chain.geometry, seg.mid_m)
        for rang, point in enumerate(points):
            demandes.append(tr.transform(point.x, point.y))
            reperes.append((seg.index, rang))

    if not demandes:
        return {}

    log.info("Sections en travers : %d sondages sur %d troncons...",
             len(demandes), len(segments))
    altitudes = elevation.elevations(demandes)

    par_troncon: dict[int, list[float | None]] = {}
    for (index, rang), z in zip(reperes, altitudes):
        par_troncon.setdefault(index, [None] * (2 * len(conf_mod.DISTANCES)))[rang] = z

    n = len(conf_mod.DISTANCES)
    resultat: dict[int, float | None] = {}
    for seg in segments:
        mesures = par_troncon.get(seg.index)
        if not mesures:
            continue
        profil = profiles.get(seg.chain_id)
        z_lit = profil.elevation_at(seg.mid_m) if profil else None
        resultat[seg.index] = conf_mod.largeur_fond_de_vallee(
            mesures[:n], mesures[n:], z_lit, largeur_troncon[seg.index])

    log.info("%s", elevation.bilan())
    return resultat


def _mesurer_largeurs(segments, chains, surfaces, accumulation):
    """Largeur du lit de chaque troncon, et nature de la surface rencontree.

    La mesure sur le polygone de surface en eau prime sur l'estimation par
    classe : celle-ci range tous les cours d'eau en quatre paliers, et la
    largeur alimente quatre criteres a la fois. Les petits ecoulements, absents
    de cette couche, gardent l'estimation.
    """
    largeurs: dict[int, float] = {}
    natures: dict[int, str] = {}
    mesures = 0

    for seg in segments:
        estimee = morpho.estimate_width(seg.props, accumulation.get(seg.edge_index, 0.0))
        if not len(surfaces):
            largeurs[seg.index] = estimee
            continue

        chain = chains[seg.chain_id]
        centre = chain.geometry.interpolate(seg.mid_m)
        perp = conf_mod.direction_perpendiculaire(chain.geometry, seg.mid_m)
        mesuree, nature = surfaces.mesurer(centre, perp)
        if nature:
            natures[seg.index] = nature
        # Un ruisseau qui traverse un etang n'est pas large de cent metres :
        # le polygone mesure est celui du plan d'eau, pas celui du lit. Prise
        # pour une largeur de lit, cette valeur fausse quatre criteres a la
        # fois -- fenetre de courbure, rapport rayon/largeur, pente de regime,
        # rapport d'encaissement -- et ecrase le troncon bien au-dela de la
        # penalite de lit stagnant, qui est deja appliquee par ailleurs. On
        # garde donc l'estimation par classe, et la nature avec elle.
        if mesuree and mesuree > 0 and not surf_src.est_stagnante(nature):
            largeurs[seg.index] = mesuree
            mesures += 1
        else:
            largeurs[seg.index] = estimee

    if len(surfaces):
        log.info("Largeur du lit : %d mesuree(s) sur %d troncons, le reste estime.",
                 mesures, len(segments))
    return largeurs, natures


def _largeurs_par_brin(segments, largeur_troncon) -> dict[int, list[tuple[float, float]]]:
    """Largeurs rangees par brin et par abscisse, pour le critere d'elargissement."""
    par_brin: dict[int, list[tuple[float, float]]] = {}
    for seg in segments:
        par_brin.setdefault(seg.chain_id, []).append((seg.start_m, largeur_troncon[seg.index]))
    for entrees in par_brin.values():
        entrees.sort()
    return par_brin


def _largeur_amont(largeurs, chain_id: int, mid_m: float, fenetre_m: float) -> float | None:
    """Largeur moyenne du bief situe juste en amont, sur le meme brin.

    Comparer un troncon a la largeur *declaree* de son propre troncon source ne
    mesurait rien : c'etait la meme valeur des deux cotes, et le critere ne se
    declenchait jamais. On regarde donc les troncons reellement situes en amont.
    """
    entrees = largeurs.get(chain_id)
    if not entrees:
        return None
    debut = mid_m - fenetre_m
    fenetre = [l for (s, l) in entrees if debut <= s < mid_m]
    if not fenetre:
        return None
    return sum(fenetre) / len(fenetre)


_CLASSES_OR = {"mine_or", "gite_or", "source_forte"}

# Les memes indices, mais lus sur la carte regionale au-dela du reseau acquis.
# Ils ne suffisent pas a declarer un affluent aurifere ; ils interdisent en
# revanche de le declarer sterile, puisqu'on sait seulement qu'il sort d'un
# secteur porteur de socle.
_CLASSES_OR_CONTEXTE = {"contexte_" + classe for classe in _CLASSES_OR}


def _affluent_aurifere(network, edge_index: int, edge_classes, portee_m: float) -> bool | None:
    """L'affluent draine-t-il une mineralisation ?

    True si un indice observe l'atteste, False si rien n'a ete vu dans un
    bassin qu'on a pu regarder en entier, None quand on ne peut pas trancher :
    geologie absente, ou bassin coupe par le bord de l'emprise et seulement
    eclaire par la carte regionale.
    """
    if not edge_classes:
        return None
    vu = {entree[0] for entree in edge_classes.get(edge_index, [])}
    if vu & _CLASSES_OR:
        return True
    contexte = bool(vu & _CLASSES_OR_CONTEXTE)
    for amont, _ in network.walk_upstream(edge_index, portee_m):
        vu = {e[0] for e in edge_classes.get(amont, [])}
        if vu & _CLASSES_OR:
            return True
        contexte = contexte or bool(vu & _CLASSES_OR_CONTEXTE)
    return None if contexte else False


def _confluence_positions(network, chains, accumulation, edge_classes=None,
                          portee_m: float = 15000.0) -> dict[int, list[tuple[float, float, object]]]:
    """Par brin : (abscisse de la confluence, poids de l'affluent, apport aurifere)."""
    confluence_nodes = network.confluence_nodes()
    out: dict[int, list[tuple[float, float, object]]] = {}

    for cid, chain in enumerate(chains):
        entries: list[tuple[float, float]] = []
        for edge_index, offset in zip(chain.edges, chain.edge_offsets):
            node = network.edges[edge_index].node_from
            if node not in confluence_nodes:
                continue
            incoming = network.in_edges.get(node, [])
            sizes = {i: accumulation.get(i, 0.0) + network.edges[i].length for i in incoming}
            if len(sizes) < 2:
                continue
            main = max(sizes.values())
            dominant = max(sizes, key=lambda i: sizes[i])
            tributaries = sum(v for v in sizes.values()) - main
            ratio = tributaries / main if main > 0 else 0.0

            # Un seul des affluents suffit a apporter de l'or au confluent.
            apports = [_affluent_aurifere(network, i, edge_classes, portee_m)
                       for i in incoming if i != dominant]
            if any(a is True for a in apports):
                aurifere = True
            elif apports and all(a is False for a in apports):
                aurifere = False
            else:
                aurifere = None
            entries.append((offset, ratio, aurifere))
        out[cid] = entries
    return out


def _propager_geochimie(network, geochimie, rayon_rattachement_m: float,
                        portee_m: float) -> dict[int, tuple[float, str, float]]:
    """Diffuse chaque analyse de sediment le long du reseau, dans les deux sens.

    Un prelevement renseigne l'amont autant que l'aval, et ce n'est pas une
    commodite : c'est la lecture meme d'une campagne de sediments de ruisseau.
    Ce qu'une station mesure a ete erode quelque part *en amont* d'elle — une
    teneur anormale y designe donc son bassin comme porteur. Et ce meme
    materiau continue *vers l'aval*, en se diluant. Les stations etant
    clairsemees (une dizaine sur une emprise de travail), s'en tenir a l'amont
    laisserait le critere muet presque partout.

    Chaque arete garde la meilleure note recue, avec la station et la distance
    qui la portent, pour que la fiche d'une cible puisse les nommer.
    """
    if not len(geochimie) or not network.edges:
        return {}, (0, 0, 0, 0)

    geometries = [e.geometry for e in network.edges]
    arbre = STRtree(geometries)
    # Emprise reelle du reseau. Les analyses sont acquises beaucoup plus large,
    # parce que le fond regional l'exige : la plupart tombent donc hors du
    # reseau, et c'est normal. Ce qui ne l'est pas, c'est une station *dans*
    # l'emprise et pourtant trop loin de tout cours d'eau -- cela signalerait
    # un rayon de rattachement trop serre, et les deux cas doivent se compter
    # separement pour qu'on puisse le voir.
    emprise = box(*MultiLineString(geometries).bounds) if geometries else None
    depart: dict[int, tuple[float, str]] = {}
    rattachees = 0
    hors_emprise = 0
    trop_loin = 0
    for point, teneur, station in zip(geochimie.points, geochimie.teneurs,
                                      geochimie.stations):
        idx = arbre.nearest(point)
        if idx is None:
            continue
        idx = int(idx)
        # Un prelevement se fait depuis une berge, rarement sur l'axe leve par
        # la BD TOPO. Au-dela du rayon, on ne peut plus dire de quel cours
        # d'eau l'echantillon provient, et le rattacher au hasard serait pire
        # que de l'ignorer.
        if geometries[idx].distance(point) > rayon_rattachement_m:
            if emprise is not None and emprise.contains(point):
                trop_loin += 1
            else:
                hors_emprise += 1
            continue
        rattachees += 1
        note = geochimie.anomalie(teneur)
        # Une station au fond regional ne renseigne rien : elle n'ensemence
        # donc pas le reseau, au lieu d'y repandre des zeros. Elle reste
        # comptee comme rattachee : confondre « pas de station ici » et
        # « une station qui ne dit rien » masquerait la minceur reelle de la
        # couverture.
        if note < geochimie_src.SEUIL_INFORMATIF:
            continue
        if idx not in depart or note > depart[idx][0]:
            depart[idx] = (note, station)

    out: dict[int, tuple[float, str, float]] = {}

    def deposer(index: int, note: float, station: str, distance: float) -> None:
        ancienne = out.get(index)
        if ancienne is None or note > ancienne[0]:
            out[index] = (note, station, distance)

    for index, (note, station) in depart.items():
        deposer(index, note, station, 0.0)
        for sens in (network.walk_upstream, network.walk_downstream):
            # Au-dela de deux fois la portee, l'attenuation tombe sous 0,14 :
            # propager plus loin coute un parcours complet du reseau par
            # station pour un apport qu'aucun autre critere ne remarquerait.
            for voisin, distance in sens(index, portee_m * 2.0):
                attenuee = note * criteria.attenuation(distance, portee_m)
                # Une anomalie trop diluee par la distance ne se distingue plus
                # du fond : la laisser passer reviendrait a faire dire a la
                # mesure le contraire de ce qu'elle dit.
                if attenuee < geochimie_src.SEUIL_INFORMATIF:
                    continue
                deposer(voisin, round(attenuee, 4), station, distance)

    # Conversion en notes de critere. Ce qui subsiste est une preuve positive,
    # d'intensite variable ; rien n'y vaut zero.
    notes = {index: (geochimie_src.note_utile(brute), station, distance)
             for index, (brute, station, distance) in out.items()}
    notes = {i: v for i, v in notes.items() if v[0] is not None}

    log.info("Geochimie : %d station(s) rattachee(s) au reseau dont %d anomale(s), "
             "%d hors de l'emprise du reseau (normal : le fond se lit large), "
             "%d dans l'emprise mais a plus de %.0f m d'un cours d'eau ; "
             "%d troncon(s) renseigne(s).",
             rattachees, len(depart), hors_emprise, trop_loin,
             rayon_rattachement_m, len(notes))
    if trop_loin > rattachees:
        log.warning("Geochimie : plus de stations ecartees pour eloignement (%d) que "
                    "rattachees (%d). Le rayon de rattachement est peut-etre trop "
                    "serre -- voir sources.geochimie.rayon_rattachement_m.",
                    trop_loin, rattachees)
    if 0 < len(depart) <= 2:
        log.warning("Geochimie : le critere ne repose que sur %d station(s) anomale(s) "
                    "pour %d troncon(s). Une seule mesure contaminee deplacerait la "
                    "zone entiere.", len(depart), len(notes))
    return notes, (rattachees, len(depart), hors_emprise, trop_loin)


def _edge_classes(network, formations, occurrences, rayon_versant_m: float) -> dict[int, list[tuple[str, str, float]]]:
    """Indices rattaches a chaque arete : lithologie traversee et occurrences
    situees a portee de versant.

    Une occurrence n'a pas besoin d'etre sur le cours d'eau : un filon livre sa
    charge au ruisseau le plus proche, en contrebas. Le rayon de versant traduit
    cette distance de transfert.

    Chaque indice porte une distance supplementaire, nulle pour tout ce qui est
    observe sur l'arete meme. Seuls les indices greffes par le contexte
    regional en portent une : ils sont vus au-dela du reseau acquis, et cette
    distance-la doit s'ajouter au trajet pour que la decroissance reste juste.
    """
    out: dict[int, list[tuple[str, str, float]]] = {}
    for edge in network.edges:
        indices: dict[str, str] = {}
        if len(formations):
            for klass, libelle in formations.at(edge.geometry):
                indices.setdefault(klass, libelle)
        if len(occurrences):
            for klass, libelle in occurrences.proches(edge.geometry, rayon_versant_m):
                indices[klass] = libelle  # l'occurrence nommee prime sur la lithologie
        out[edge.index] = [(klass, libelle, 0.0) for klass, libelle in sorted(indices.items())]
    return out


# Parts de surface au-dela desquelles on accorde au bassin invisible une
# lithologie favorable. Elles se lisent sur une carte au millionieme : deux
# paliers suffisent, la donnee n'en supporte pas davantage.
SEUIL_CONTEXTE_FORT = 0.55
SEUIL_CONTEXTE_MODERE = 0.25

# Tolerance de detection du bord de l'emprise acquise. Genereuse a dessein :
# l'emprise est demandee en WGS84 et testee en Lambert-93, et la convergence
# des meridiens fait tourner le rectangle de plus d'un degre a l'ouest de la
# France, soit quelques centaines de metres d'ecart sur une fenetre de 20 km.
_BORD_M = 1000.0

# Largeur de lit au-dela de laquelle une tete de reseau ne peut pas etre une
# source, ou qu'elle se trouve : aucun ruisseau ne nait large de cinq metres.
# Le cas se produit quand la couche hydrographique s'arrete avant l'amont reel,
# et le test de bord ne l'attrape pas.
_LARGEUR_NON_SOURCE_M = 5.0

_LITHO_EN_CLAIR = {
    "source_forte": "encaissant filonien",
    "source_moderee": "socle cristallin ou metamorphique",
    "placer": "alluvions",
    "defavorable": "couverture sedimentaire",
    "neutre": "lithologie indeterminee",
    "inconnu": "lithologie non renseignee",
}


def _libelle_parts(parts: dict[str, float]) -> str:
    """Composition du secteur amont, en clair, pour la fiche d'une cible."""
    ordre = sorted(parts.items(), key=lambda kv: -kv[1])
    lisible = ["%s %d %%" % (_LITHO_EN_CLAIR.get(k, k), round(v * 100))
               for k, v in ordre[:3] if v >= 0.05]
    if not lisible:
        return "secteur amont"
    return "secteur amont : " + ", ".join(lisible)


def _secteur_amont(edge, rayon_m: float):
    """Demi-disque ouvert vers l'amont a partir de la tete d'une arete.

    Faute de connaitre le bassin reel, on prend le demi-plan d'ou le cours
    d'eau arrive : c'est exactement ce que fait un prospecteur devant une carte
    geologique, et cela suffit a distinguer un ruisseau qui descend du socle
    d'un ruisseau qui descend de la craie.
    """
    coords = list(edge.geometry.coords)
    if len(coords) < 2 or rayon_m <= 0:
        return None
    tete, aval = coords[0], coords[-1]
    dx, dy = tete[0] - aval[0], tete[1] - aval[1]
    if math.hypot(dx, dy) <= 0:
        return None
    theta = math.atan2(dy, dx)

    pas = 24
    points = [(tete[0], tete[1])]
    for i in range(pas + 1):
        angle = theta - math.pi / 2 + math.pi * i / pas
        points.append((tete[0] + rayon_m * math.cos(angle),
                       tete[1] + rayon_m * math.sin(angle)))
    return Polygon(points)


def _secteur_inconnu(tete, edge, rayon_m: float, bassins, emprise_contexte,
                     fenetre_acquise):
    """Emprise du terrain qui alimente une tete de reseau sans qu'on l'ait vu.

    Quand le bassin versant est connu, c'est exactement la part de ce bassin
    qui tombe hors de la fenetre acquise : tout ce qui est dedans, on l'a deja
    lu arete par arete. On la borne a l'emprise de contexte, au-dela de
    laquelle aucune geologie n'a ete telechargee.

    Sans bassin versant -- service muet, ou tete posee hors de tout polygone --
    on retombe sur le demi-disque amont, plus grossier mais toujours oriente
    dans la bonne direction.
    """
    if bassins is not None and len(bassins):
        bassin, _toponyme = bassins.contenant(tete)
        if bassin is not None:
            secteur = bassin.difference(fenetre_acquise)
            if emprise_contexte is not None:
                secteur = secteur.intersection(emprise_contexte)
            if not secteur.is_empty and secteur.area > 0:
                return secteur
    return _secteur_amont(edge, rayon_m)


def _greffer_contexte(network, edge_classes, formations, occurrences,
                      bbox_acquise, rayon_m: float, bassins=None,
                      emprise_contexte=None) -> int:
    """Donne aux tetes de reseau coupees par le bord de l'emprise la geologie
    du secteur d'ou elles descendent.

    Une tete posee sur le bord n'est pas une source : c'est le point ou un
    bassin qu'on n'a pas acquis se deverse dans le reseau connu. Le Salat entre
    dans la fenetre en drainant deja des centaines de kilometres carres de
    socle pyreneen ; ne rien lui accorder revient a le declarer sterile faute
    de l'avoir regarde. L'Eure entre en drainant de la craie et doit rester
    sterile pour la meme lecture. C'est cette dissymetrie que la carte
    regionale tranche, et elle seule : le reseau, lui, coute trop cher pour
    etre acquis sur des dizaines de kilometres.
    """
    if rayon_m <= 0 or (not len(formations) and not len(occurrences)):
        return 0

    minx, miny, maxx, maxy = bbox_acquise
    fenetre_acquise = box(minx, miny, maxx, maxy)
    greffes = 0
    for index in network.tetes():
        edge = network.edges[index]
        x, y = edge.geometry.coords[0][:2]
        au_bord = (x - minx < _BORD_M or maxx - x < _BORD_M
                   or y - miny < _BORD_M or maxy - y < _BORD_M)
        largeur = _parse_width(edge.props) or 0.0
        if not au_bord and largeur < _LARGEUR_NON_SOURCE_M:
            continue   # vraie source : son bassin tient deja dans le reseau

        tete = Point(x, y)
        secteur = _secteur_inconnu(tete, edge, rayon_m, bassins,
                                   emprise_contexte, fenetre_acquise)
        if secteur is None or secteur.is_empty:
            continue
        trouves: dict[str, tuple[str, float]] = {}

        if len(formations):
            parts = formations.parts(secteur)
            fort = parts.get("source_forte", 0.0)
            favorable = fort + parts.get("source_moderee", 0.0)
            classe = ("contexte_source_forte" if fort >= SEUIL_CONTEXTE_FORT
                      else "contexte_source_moderee" if favorable >= SEUIL_CONTEXTE_MODERE
                      else None)
            if classe:
                # Distance au socle *le plus proche*, et non au centre du
                # secteur. Une lithologie n'est pas une source ponctuelle dont
                # il faudrait mesurer l'eloignement : des lors qu'elle affleure
                # quelque part en amont, le ruisseau qui en descend rejoint le
                # reseau connu a cette distance-la. Mesurer jusqu'au centre du
                # demi-disque ajoutait dix kilometres de decroissance a un
                # indice deja decote, et le rendait inerte.
                trouves[classe] = (_libelle_parts(parts),
                                   formations.distance_favorable(secteur, tete))

        if len(occurrences):
            for klass, libelle, distance in occurrences.dans_secteur(secteur, tete):
                cle = "contexte_" + klass
                if cle not in trouves or distance < trouves[cle][1]:
                    trouves[cle] = (libelle, distance)

        if not trouves:
            continue
        existants = edge_classes.setdefault(index, [])
        existants.extend((klass, libelle, offset)
                         for klass, (libelle, offset) in sorted(trouves.items()))
        greffes += 1

    if greffes:
        log.info("Contexte regional greffe sur %d tete(s) de reseau coupee(s) par le bord.",
                 greffes)
    return greffes


def _upstream_contributions(network, edge_index: int, edge_classes, scale_m: float,
                            cache, accumulation):
    """Indices du bassin amont : (classe, distance, bassin draine, libelle).

    Le bassin draine au point ou l'indice alimente le reseau permet d'estimer
    la dilution subie jusqu'au troncon etudie : une meme source ne pese pas
    autant selon qu'elle nourrit un ruisseau ou un fleuve.
    """
    if edge_index in cache:
        return cache[edge_index]

    def bassin(i: int) -> float:
        return accumulation.get(i, 0.0) + network.edges[i].length

    contributions = [(klass, offset, bassin(edge_index), libelle)
                     for klass, libelle, offset in edge_classes.get(edge_index, [])]
    for up_index, distance in network.walk_upstream(edge_index, scale_m * 3.0):
        for klass, libelle, offset in edge_classes.get(up_index, []):
            contributions.append((klass, distance + offset, bassin(up_index), libelle))

    cache[edge_index] = contributions
    return contributions


def _score_segment(seg, network, chains, profiles, accumulation, confluences,
                   formations, faults, occurrences, edge_classes, upstream_cache,
                   largeurs, largeur_troncon, nature_lit, routes, confinements,
                   weights, decay, upstream_scale, exposant_dilution,
                   sinu_win, slope_win, projected, penalite_stagnant,
                   anomalies) -> None:
    chain = chains[seg.chain_id]
    mid = seg.mid_m
    upstream_len = accumulation.get(seg.edge_index, 0.0)

    # --- morphometrie
    width = largeur_troncon[seg.index]
    sinuos = morpho.sinuosity(chain.geometry, mid, sinu_win)
    radius, turn = morpho.curvature(chain.geometry, mid, morpho.curvature_window(width))
    scores: dict[str, float] = {
        "meander_inner_bend": morpho.meander_score(radius, width, sinuos),
    }

    # --- profil en long
    profile = profiles.get(seg.chain_id)
    local_slope = upstream_slope = None
    coverage = 0.0
    if profile is not None:
        coverage = profile.coverage
        local_slope = profile.slope(seg.start_m, seg.start_m + seg.length)
        upstream_slope = profile.slope(max(0.0, mid - slope_win - seg.length / 2), max(1.0, mid - seg.length / 2))
        scores["slope_break"] = prof_mod.slope_break_score(
            upstream_slope, local_slope, slope_win)
        scores["low_gradient"] = prof_mod.low_gradient_score(local_slope, width)

        local_power = prof_mod.specific_stream_power(local_slope, upstream_len, width)
        upstream_power = prof_mod.specific_stream_power(upstream_slope, max(upstream_len - slope_win, 100.0), width)
        scores["stream_power_drop"] = prof_mod.stream_power_drop_score(upstream_power, local_power)

    # --- confluence
    entries = confluences.get(seg.chain_id, [])
    upstream_conf = [(mid - pos, ratio, aurifere)
                     for pos, ratio, aurifere in entries if pos <= mid]
    # Distance a la confluence retenue, exportee telle quelle : sur le terrain,
    # « confluence a 120 m en amont » se verifie a l'oeil, pas une note de 0,3.
    confluence_m = None
    if upstream_conf:
        distance, ratio, aurifere = min(upstream_conf, key=lambda t: t[0])
        confluence_m = round(distance)
        scores["confluence"] = criteria.confluence_score(
            distance, ratio, float(decay.get("confluence_m", 400)), aurifere)
    else:
        scores["confluence"] = 0.0

    # --- encaissement de la vallee
    if seg.index in confinements:
        largeur_vallee = confinements[seg.index]
        scores["confinement"] = conf_mod.score(largeur_vallee, width)
        seg.metrics_extra = {"largeur_vallee_m": largeur_vallee}

    # --- elargissement
    upstream_width = _largeur_amont(largeurs, seg.chain_id, mid, slope_win)
    scores["width_expansion"] = criteria.width_expansion_score(width, upstream_width)

    # --- geologie et occurrences
    has_geology = len(formations) > 0 or len(occurrences) > 0
    if has_geology:
        local_classes = [e[0] for e in edge_classes.get(seg.edge_index, [])]
        scores["placer_host"] = criteria.placer_host_score(local_classes)
        contributions = _upstream_contributions(
            network, seg.edge_index, edge_classes, upstream_scale, upstream_cache, accumulation)
        bassin_local = upstream_len + network.edges[seg.edge_index].length
        scores["upstream_source"] = criteria.upstream_source_score(
            contributions, upstream_scale, bassin_local, exposant_dilution)

        gagnante = criteria.meilleure_contribution(
            contributions, upstream_scale, bassin_local, exposant_dilution)
        if gagnante:
            klass, distance, _bassin, libelle = gagnante
            seg.props["indice_amont"] = _NOMS_INDICE.get(klass, klass)
            seg.props["indice_amont_detail"] = libelle or None
            seg.props["indice_amont_km"] = round(distance / 1000.0, 2)
    # --- geochimie du sediment
    # Absent du dictionnaire quand rien n'a ete preleve dans le bassin
    # regarde : les stations sont clairsemees, et l'absence de prelevement
    # n'est pas l'absence d'arsenic. Le modele traite un critere manquant
    # comme inconnu, non comme nul -- c'est toute la difference.
    anomalie = anomalies.get(seg.edge_index)
    if anomalie is not None:
        scores["anomalie_geochimique"] = anomalie[0]
        seg.props["anomalie_station"] = anomalie[1]
        seg.props["anomalie_km"] = round(anomalie[2] / 1000.0, 2)

    if len(faults):
        scores["fault_proximity"] = criteria.fault_proximity_score(
            faults.distance(seg.geometry), float(decay.get("fault_m", 800)))

    # --- agregation
    total = model.aggregate(scores, weights)
    deux_facteurs = model.facteurs(scores, weights)

    # Un lit noye dans une retenue est disqualifie, non penalise a la marge :
    # l'eau y stagne, les fines recouvrent le fond, et l'or se retrouve sous
    # des metres de vase. Aucune qualite geometrique du lit n'y change rien,
    # d'ou un facteur applique au score entier plutot qu'un critere de plus.
    stagnant = surf_src.est_stagnante(nature_lit.get(seg.index))
    if stagnant:
        total = round(total * penalite_stagnant, 4)

    distance_acces, voie_acces = routes.plus_proche(seg.geometry) if len(routes) else (None, None)
    seg.metrics = {
        "score": total,
        "piegeage": deux_facteurs["piegeage"],
        "disponibilite": deux_facteurs["disponibilite"],
        "scores": scores,
        "explication": model.explain(scores, weights),
        "confiance": model.confidence(coverage, has_geology),
        "sinuosite": round(sinuos, 3),
        "rayon_courbure_m": None if radius == float("inf") else round(radius, 1),
        "intrados": morpho.inner_bank_label(turn),
        "largeur_estimee_m": round(width, 1),
        "pente_locale": None if local_slope is None else round(local_slope, 5),
        "pente_amont": None if upstream_slope is None else round(upstream_slope, 5),
        "chevelu_amont_km": round(upstream_len / 1000.0, 2),
        "largeur_vallee_m": confinements.get(seg.index),
        "largeur_mesuree": seg.index in nature_lit or None,
        "nature_du_lit": nature_lit.get(seg.index),
        "lit_stagnant": stagnant,
        "acces_m": distance_acces,
        "acces_voie": voie_acces,
        "altitude_m": None if profile is None else _round_opt(profile.elevation_at(mid)),
        "confluence_m": confluence_m,
    }


def _round_opt(value, ndigits: int = 1):
    return None if value is None else round(value, ndigits)
