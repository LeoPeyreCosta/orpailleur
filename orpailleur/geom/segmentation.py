"""Chainage du reseau en brins continus, puis decoupage en troncons analysables.

La BD TOPO decoupe les cours d'eau de facon arbitraire (changement d'attribut,
limite administrative). Analyser chaque troncon isolement casserait les fenetres
glissantes (sinuosite, rupture de pente) a chaque decoupe. On reconstitue donc
d'abord des brins continus amont -> aval en suivant, a chaque confluence, le
contributeur dominant -- c'est la regle classique de tracage du cours principal.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import LineString

log = logging.getLogger(__name__)


@dataclass
class Chain:
    """Suite d'aretes formant un ecoulement continu."""
    edges: list[int]
    geometry: LineString
    # Position curviligne du debut de chaque arete le long du brin.
    edge_offsets: list[float] = field(default_factory=list)


@dataclass
class Segment:
    index: int
    geometry: LineString
    chain_id: int
    edge_index: int
    start_m: float          # abscisse curviligne du debut, le long du brin
    props: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def length(self) -> float:
        return self.geometry.length

    @property
    def mid_m(self) -> float:
        return self.start_m + self.length / 2.0


def build_chains(net, accumulation: dict[int, float]) -> list[Chain]:
    """Reconstitue les brins continus du reseau."""
    successor: dict[int, int] = {}
    has_predecessor: set[int] = set()

    for node, incoming in net.in_edges.items():
        outgoing = net.out_edges.get(node, [])
        if not outgoing or not incoming:
            continue
        # A une confluence, le brin se poursuit par le plus gros contributeur.
        dominant = max(incoming, key=lambda i: accumulation.get(i, 0.0) + net.edges[i].length)
        downstream = outgoing[0]
        if downstream not in has_predecessor:
            successor[dominant] = downstream
            has_predecessor.add(downstream)

    chains: list[Chain] = []
    consumed: set[int] = set()
    heads = [e.index for e in net.edges if e.index not in has_predecessor]

    for head in sorted(heads, key=lambda i: -accumulation.get(i, 0.0)):
        if head in consumed:
            continue
        members: list[int] = []
        current: int | None = head
        while current is not None and current not in consumed:
            consumed.add(current)
            members.append(current)
            current = successor.get(current)
        chains.append(_assemble(members, net, len(chains)))

    # Aretes isolees par un cycle : chacune devient son propre brin.
    for edge in net.edges:
        if edge.index not in consumed:
            chains.append(_assemble([edge.index], net, len(chains)))

    log.info("Chainage : %d brins pour %d troncons source.", len(chains), len(net.edges))
    return chains


def _assemble(members: list[int], net, chain_id: int) -> Chain:
    coords: list[tuple[float, float]] = []
    offsets: list[float] = []
    running = 0.0
    for idx in members:
        # Les deux premieres valeurs seulement : un Z residuel melange a des
        # points 2D rendrait la ligne inconstructible, et ferait echouer une
        # analyse entiere pour un troncon.
        edge_coords = [(c[0], c[1]) for c in net.edges[idx].geometry.coords]
        offsets.append(running)
        running += net.edges[idx].geometry.length
        if coords and coords[-1] == edge_coords[0]:
            edge_coords = edge_coords[1:]
        coords.extend(edge_coords)
    geometry = LineString(coords) if len(coords) >= 2 else net.edges[members[0]].geometry
    return Chain(edges=members, geometry=geometry, edge_offsets=offsets)


def cut(chain: Chain, chain_id: int, net, target_length: float, start_index: int) -> list[Segment]:
    """Decoupe un brin en troncons de longueur voisine de target_length.

    La derniere portion est fusionnee avec la precedente si elle est trop courte,
    afin de ne pas produire de troncons residuels non representatifs.
    """
    total = chain.geometry.length
    if total <= 0:
        return []

    count = max(1, int(round(total / target_length)))
    step = total / count
    if count > 1 and total - (count - 1) * step < target_length * 0.4:
        count -= 1
        step = total / count

    segments: list[Segment] = []
    for i in range(count):
        start = i * step
        end = total if i == count - 1 else (i + 1) * step
        geom = _substring(chain.geometry, start, end)
        if geom is None or geom.length < 1.0:
            continue
        edge_index = _edge_at(chain, (start + end) / 2.0)
        segments.append(Segment(
            index=start_index + len(segments),
            geometry=geom,
            chain_id=chain_id,
            edge_index=edge_index,
            start_m=start,
            props=dict(net.edges[edge_index].props),
        ))
    return segments


def _edge_at(chain: Chain, distance: float) -> int:
    """Arete source couvrant une abscisse curviligne du brin."""
    chosen = chain.edges[0]
    for edge_index, offset in zip(chain.edges, chain.edge_offsets):
        if offset <= distance:
            chosen = edge_index
        else:
            break
    return chosen


def _substring(line: LineString, start: float, end: float) -> LineString | None:
    """Portion de ligne entre deux abscisses curvilignes (shapely >= 2 safe)."""
    if end <= start:
        return None
    coords = [(line.interpolate(start).x, line.interpolate(start).y)]
    running = 0.0
    for a, b in zip(line.coords[:-1], line.coords[1:]):
        seg_len = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
        node_at = running + seg_len
        if start < node_at < end:
            coords.append((b[0], b[1]))
        running = node_at
        if running >= end:
            break
    tail = line.interpolate(end)
    coords.append((tail.x, tail.y))

    cleaned = [coords[0]]
    for pt in coords[1:]:
        if pt != cleaned[-1]:
            cleaned.append(pt)
    return LineString(cleaned) if len(cleaned) >= 2 else None


def segment_network(net, accumulation: dict[int, float], target_length: float):
    """Retourne (brins, troncons) prets pour la morphometrie."""
    chains = build_chains(net, accumulation)
    segments: list[Segment] = []
    for chain_id, chain in enumerate(chains):
        segments.extend(cut(chain, chain_id, net, target_length, len(segments)))
    log.info("Segmentation : %d troncons de ~%d m.", len(segments), int(target_length))
    return chains, segments
