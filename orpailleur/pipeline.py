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

from shapely.geometry import Point

from .geo import bbox_to, feature, reproject
from .geom import morphometry as morpho
from .geom import network as net_mod
from .geom import profile as prof_mod
from .geom import segmentation as seg_mod
from .scoring import criteria, model
from .sources import geology as geo_src
from .sources import hydro as hydro_src
from .sources.elevation import ElevationClient

log = logging.getLogger(__name__)


def run(cfg, bbox_wgs84, *, with_geology: bool = True, with_elevation: bool = True) -> dict[str, Any]:
    projected = cfg.get("crs.projected", "EPSG:2154")
    geographic = cfg.get("crs.geographic", "EPSG:4326")
    seg_len = float(cfg.get("segmentation.segment_length_m", 200))
    step = float(cfg.get("segmentation.profile_sampling_m", 25))
    sinu_win = float(cfg.get("segmentation.sinuosity_window_m", 600))
    slope_win = float(cfg.get("segmentation.slope_window_m", 400))
    snap = float(cfg.get("segmentation.node_snap_m", 2.0))

    # 1. Reseau -------------------------------------------------------------
    log.info("Acquisition du reseau hydrographique...")
    raw = hydro_src.fetch_network(cfg, bbox_wgs84)
    if not raw:
        raise RuntimeError("Aucun cours d'eau trouve sur cette emprise.")
    feats = hydro_src.explode_to_projected(raw, geographic, projected)
    network = net_mod.build(feats, snap_m=snap)

    # 2. Orientation de l'ecoulement ---------------------------------------
    elevation = ElevationClient(cfg) if with_elevation else None
    if elevation:
        log.info("Altitude des extremites (%d troncons)...", len(network.edges))
        network.orient_by_elevation(_endpoint_elevations(network, elevation, projected))
    else:
        log.warning("Altimetrie desactivee : orientation laissee au sens de numerisation.")

    # 3. Cumul amont, chainage, segmentation --------------------------------
    accumulation = network.upstream_length()
    chains, segments = seg_mod.segment_network(network, accumulation, seg_len)
    if not segments:
        raise RuntimeError("La segmentation n'a produit aucun troncon.")

    # 4. Profils en long ----------------------------------------------------
    profiles: dict[int, prof_mod.LongProfile] = {}
    if elevation:
        log.info("Profils en long sur %d brins...", len(chains))
        for cid, chain in enumerate(chains):
            distances, zs = elevation.profile_along(chain.geometry, projected, step)
            profiles[cid] = prof_mod.LongProfile(distances, zs)

    # 5. Geologie -----------------------------------------------------------
    formations = geo_src.GeologyLayer([], [], [])
    faults = geo_src.FaultLayer([])
    if with_geology:
        log.info("Acquisition de la geologie BRGM...")
        formations = geo_src.fetch_formations(cfg, bbox_wgs84, projected)
        faults = geo_src.fetch_faults(cfg, bbox_wgs84, projected)

    edge_classes = _edge_lithology(network, formations) if len(formations) else {}
    confluences = _confluence_positions(network, chains, accumulation)

    # 6. Metriques et score par troncon -------------------------------------
    weights = cfg.weights
    decay = cfg.section("scoring.decay")
    upstream_scale = float(decay.get("upstream_source_m", 15000))
    upstream_cache: dict[int, list[tuple[str, float]]] = {}

    for seg in segments:
        _score_segment(
            seg, network, chains, profiles, accumulation, confluences,
            formations, faults, edge_classes, upstream_cache,
            weights, decay, upstream_scale, sinu_win, slope_win, projected,
        )

    model.rank(segments, float(cfg.get("scoring.target_threshold", 0.55)))
    return {
        "segments": segments,
        "network": network,
        "chains": chains,
        "n_formations": len(formations),
        "n_faults": len(faults),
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


def _confluence_positions(network, chains, accumulation) -> dict[int, list[tuple[float, float]]]:
    """Par brin : liste des (abscisse de la confluence, poids de l'affluent)."""
    confluence_nodes = network.confluence_nodes()
    out: dict[int, list[tuple[float, float]]] = {}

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
            tributaries = sum(v for v in sizes.values()) - main
            ratio = tributaries / main if main > 0 else 0.0
            entries.append((offset, ratio))
        out[cid] = entries
    return out


def _edge_lithology(network, formations: geo_src.GeologyLayer) -> dict[int, list[str]]:
    """Classes lithologiques traversees par chaque arete."""
    out: dict[int, list[str]] = {}
    for edge in network.edges:
        hits = formations.at(edge.geometry)
        out[edge.index] = sorted({klass for klass, _ in hits})
    return out


def _upstream_contributions(network, edge_index: int, edge_classes, scale_m: float,
                            cache: dict[int, list[tuple[str, float]]]):
    """Classes lithologiques du bassin amont, avec leur distance."""
    if edge_index in cache:
        return cache[edge_index]

    contributions: list[tuple[str, float]] = []
    for klass in edge_classes.get(edge_index, []):
        contributions.append((klass, 0.0))
    for up_index, distance in network.walk_upstream(edge_index, scale_m * 3.0):
        for klass in edge_classes.get(up_index, []):
            contributions.append((klass, distance))

    cache[edge_index] = contributions
    return contributions


def _score_segment(seg, network, chains, profiles, accumulation, confluences,
                   formations, faults, edge_classes, upstream_cache,
                   weights, decay, upstream_scale, sinu_win, slope_win, projected) -> None:
    chain = chains[seg.chain_id]
    mid = seg.mid_m
    upstream_len = accumulation.get(seg.edge_index, 0.0)

    # --- morphometrie
    width = morpho.estimate_width(seg.props, upstream_len)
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
        scores["slope_break"] = prof_mod.slope_break_score(upstream_slope, local_slope)
        scores["low_gradient"] = prof_mod.low_gradient_score(local_slope)

        local_power = prof_mod.specific_stream_power(local_slope, upstream_len, width)
        upstream_power = prof_mod.specific_stream_power(upstream_slope, max(upstream_len - slope_win, 100.0), width)
        scores["stream_power_drop"] = prof_mod.stream_power_drop_score(upstream_power, local_power)

    # --- confluence
    entries = confluences.get(seg.chain_id, [])
    upstream_conf = [(mid - pos, ratio) for pos, ratio in entries if pos <= mid]
    if upstream_conf:
        distance, ratio = min(upstream_conf, key=lambda t: t[0])
        scores["confluence"] = criteria.confluence_score(distance, ratio, float(decay.get("confluence_m", 400)))
    else:
        scores["confluence"] = 0.0

    # --- elargissement
    upstream_width = morpho.estimate_width(seg.props, max(upstream_len - slope_win, 100.0))
    scores["width_expansion"] = criteria.width_expansion_score(width, upstream_width)

    # --- geologie
    has_geology = len(formations) > 0
    if has_geology:
        local_classes = edge_classes.get(seg.edge_index, [])
        scores["placer_host"] = criteria.placer_host_score(local_classes)
        contributions = _upstream_contributions(network, seg.edge_index, edge_classes, upstream_scale, upstream_cache)
        scores["upstream_source"] = criteria.upstream_source_score(contributions, upstream_scale)
    if len(faults):
        scores["fault_proximity"] = criteria.fault_proximity_score(
            faults.distance(seg.geometry), float(decay.get("fault_m", 800)))

    # --- agregation
    total = model.aggregate(scores, weights)
    seg.metrics = {
        "score": total,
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
        "altitude_m": None if profile is None else _round_opt(profile.elevation_at(mid)),
    }


def _round_opt(value, ndigits: int = 1):
    return None if value is None else round(value, ndigits)
