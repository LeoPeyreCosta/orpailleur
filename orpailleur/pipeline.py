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
from typing import Any

from shapely.geometry import Point, box

from .geo import bbox_elargie, bbox_to, feature, reproject
from .geom import confinement as conf_mod
from .geom import morphometry as morpho
from .geom import network as net_mod
from .geom import profile as prof_mod
from .geom import segmentation as seg_mod
from .scoring import criteria, model
from .sources import geology as geo_src
from .sources import acces as acces_src
from .sources import gites as gites_src
from .sources import hydro as hydro_src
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


def run(cfg, bbox_wgs84, *, with_geology: bool = True, with_elevation: bool = True) -> dict[str, Any]:
    projected = cfg.get("crs.projected", "EPSG:2154")
    geographic = cfg.get("crs.geographic", "EPSG:4326")
    seg_len = float(cfg.get("segmentation.segment_length_m", 200))
    step = float(cfg.get("segmentation.profile_sampling_m", 25))
    sinu_win = float(cfg.get("segmentation.sinuosity_window_m", 600))
    slope_win = float(cfg.get("segmentation.slope_window_m", 400))
    snap = float(cfg.get("segmentation.node_snap_m", 2.0))
    marge = float(cfg.get("segmentation.marge_amont_m", 6000))

    # Emprise elargie : la source primaire d'un troncon est presque toujours
    # hors de la fenetre demandee, puisqu'elle est en amont. Tout est acquis
    # large, seuls les troncons de la fenetre sont scores et rendus.
    bbox_large = bbox_elargie(bbox_wgs84, marge, projected)
    interet = box(*bbox_to(bbox_wgs84, geographic, projected))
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
    if with_geology:
        log.info("Acquisition de la geologie BRGM...")
        formations = geo_src.fetch_formations(cfg, bbox_large, projected)
        faults = geo_src.fetch_faults(cfg, bbox_large, projected)
        log.info("Acquisition des gites et anciennes mines...")
        occurrences = gites_src.fetch(cfg, bbox_large, projected)

    log.info("Acquisition des surfaces en eau...")
    surfaces = surf_src.fetch(cfg, bbox_large, projected)

    # Le reseau routier n'a pas besoin de la marge amont : seule compte la voie
    # la plus proche des cibles, donc une marge modeste autour de la fenetre.
    bbox_acces = bbox_elargie(bbox_wgs84, float(cfg.get("sources.acces.marge_m", 2500)), projected)
    log.info("Acquisition du reseau d'acces...")
    routes = acces_src.fetch(cfg, bbox_acces, projected)

    rayon = float(cfg.get("sources.occurrences.rayon_versant_m", 2000))
    edge_classes = _edge_classes(network, formations, occurrences, rayon)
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
            sinu_win, slope_win, projected, penalite_stagnant,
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
        if mesuree and mesuree > 0:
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


def _affluent_aurifere(network, edge_index: int, edge_classes, portee_m: float) -> bool | None:
    """L'affluent draine-t-il une mineralisation ? None si la geologie manque."""
    if not edge_classes:
        return None
    vu = {k for k, _ in edge_classes.get(edge_index, [])}
    if vu & _CLASSES_OR:
        return True
    for amont, _ in network.walk_upstream(edge_index, portee_m):
        if {k for k, _ in edge_classes.get(amont, [])} & _CLASSES_OR:
            return True
    return False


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


def _edge_classes(network, formations, occurrences, rayon_versant_m: float) -> dict[int, list[str]]:
    """Indices rattaches a chaque arete : lithologie traversee et occurrences
    situees a portee de versant.

    Une occurrence n'a pas besoin d'etre sur le cours d'eau : un filon livre sa
    charge au ruisseau le plus proche, en contrebas. Le rayon de versant traduit
    cette distance de transfert.
    """
    out: dict[int, list[tuple[str, str]]] = {}
    for edge in network.edges:
        indices: dict[str, str] = {}
        if len(formations):
            for klass, libelle in formations.at(edge.geometry):
                indices.setdefault(klass, libelle)
        if len(occurrences):
            for klass, libelle in occurrences.proches(edge.geometry, rayon_versant_m):
                indices[klass] = libelle  # l'occurrence nommee prime sur la lithologie
        out[edge.index] = sorted(indices.items())
    return out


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

    contributions = [(klass, 0.0, bassin(edge_index), libelle)
                     for klass, libelle in edge_classes.get(edge_index, [])]
    for up_index, distance in network.walk_upstream(edge_index, scale_m * 3.0):
        for klass, libelle in edge_classes.get(up_index, []):
            contributions.append((klass, distance, bassin(up_index), libelle))

    cache[edge_index] = contributions
    return contributions


def _score_segment(seg, network, chains, profiles, accumulation, confluences,
                   formations, faults, occurrences, edge_classes, upstream_cache,
                   largeurs, largeur_troncon, nature_lit, routes, confinements,
                   weights, decay, upstream_scale, exposant_dilution,
                   sinu_win, slope_win, projected, penalite_stagnant) -> None:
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
    if upstream_conf:
        distance, ratio, aurifere = min(upstream_conf, key=lambda t: t[0])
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
        local_classes = [k for k, _ in edge_classes.get(seg.edge_index, [])]
        scores["placer_host"] = criteria.placer_host_score(local_classes)
        contributions = _upstream_contributions(
            network, seg.edge_index, edge_classes, upstream_scale, upstream_cache, accumulation)
        bassin_local = upstream_len + network.edges[seg.edge_index].length
        scores["upstream_source"] = criteria.upstream_source_score(
            [(k, d, b) for k, d, b, _ in contributions], upstream_scale,
            bassin_local, exposant_dilution)

        gagnante = criteria.meilleure_contribution(contributions, upstream_scale)
        if gagnante:
            klass, distance, _bassin, libelle = gagnante
            seg.props["indice_amont"] = _NOMS_INDICE.get(klass, klass)
            seg.props["indice_amont_detail"] = libelle or None
            seg.props["indice_amont_km"] = round(distance / 1000.0, 2)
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
    }


def _round_opt(value, ndigits: int = 1):
    return None if value is None else round(value, ndigits)
