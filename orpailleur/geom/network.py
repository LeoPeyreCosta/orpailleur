"""Construction et exploitation du graphe hydrographique.

Trois services rendus au modele de scoring :
  1. l'orientation de l'ecoulement, deduite de l'altitude et non d'un attribut
     declaratif (plus robuste, et valable aussi pour le repli OpenStreetMap) ;
  2. la longueur cumulee du chevelu amont, qui sert de proxy de surface de
     bassin versant -- donc de debit -- sans calcul de flow accumulation sur MNT ;
  3. la remontee du reseau vers l'amont, qui permet de savoir si un troncon est
     alimente par une formation potentiellement aurifere.
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Iterable

from shapely.geometry import LineString, Point

log = logging.getLogger(__name__)


@dataclass
class Edge:
    index: int
    geometry: LineString
    props: dict[str, Any]
    node_from: int = -1
    node_to: int = -1
    z_from: float | None = None
    z_to: float | None = None

    @property
    def length(self) -> float:
        return self.geometry.length

    @property
    def drop(self) -> float | None:
        """Denivele positif de l'amont vers l'aval."""
        if self.z_from is None or self.z_to is None:
            return None
        return self.z_from - self.z_to


class Network:
    def __init__(self, edges: list[Edge], snap_m: float = 2.0):
        self.edges = edges
        self.snap_m = snap_m
        self.out_edges: dict[int, list[int]] = defaultdict(list)
        self.in_edges: dict[int, list[int]] = defaultdict(list)
        self._index_nodes()

    # ------------------------------------------------------------------ noeuds

    def _node_key(self, point: Point) -> tuple[int, int]:
        s = max(self.snap_m, 1e-6)
        return (int(round(point.x / s)), int(round(point.y / s)))

    def _index_nodes(self) -> None:
        keys: dict[tuple[int, int], int] = {}

        def node_id(pt: Point) -> int:
            key = self._node_key(pt)
            if key not in keys:
                keys[key] = len(keys)
            return keys[key]

        for edge in self.edges:
            coords = list(edge.geometry.coords)
            edge.node_from = node_id(Point(coords[0]))
            edge.node_to = node_id(Point(coords[-1]))
        self.n_nodes = len(keys)
        self._rebuild_adjacency()

    def _rebuild_adjacency(self) -> None:
        self.out_edges.clear()
        self.in_edges.clear()
        for edge in self.edges:
            self.out_edges[edge.node_from].append(edge.index)
            self.in_edges[edge.node_to].append(edge.index)

    # ------------------------------------------------------------- orientation

    def orient_by_elevation(self, elevations: dict[int, tuple[float | None, float | None]]) -> int:
        """Retourne les aretes remontant la pente. Renvoie le nombre d'inversions.

        Une arete dont les deux altitudes sont inconnues ou egales est laissee
        dans son sens de numerisation, qui suit deja l'ecoulement en BD TOPO.
        """
        flipped = 0
        for edge in self.edges:
            z_from, z_to = elevations.get(edge.index, (None, None))
            if z_from is None or z_to is None:
                edge.z_from, edge.z_to = z_from, z_to
                continue
            if z_to > z_from:  # la fin est plus haute que le debut : on inverse
                edge.geometry = LineString(list(edge.geometry.coords)[::-1])
                z_from, z_to = z_to, z_from
                flipped += 1
            edge.z_from, edge.z_to = z_from, z_to

        if flipped:
            self._index_nodes()
            log.info("Orientation de l'ecoulement : %d troncons inverses.", flipped)
        return flipped

    # -------------------------------------------------------------- topologie

    def _topological_order(self) -> list[int]:
        """Ordre amont -> aval. Les aretes prises dans un cycle sont ajoutees a la fin."""
        indegree = {e.index: 0 for e in self.edges}
        for edge in self.edges:
            indegree[edge.index] = len(self.in_edges.get(edge.node_from, []))

        queue = deque(i for i, d in indegree.items() if d == 0)
        order: list[int] = []
        seen = set()
        while queue:
            idx = queue.popleft()
            if idx in seen:
                continue
            seen.add(idx)
            order.append(idx)
            edge = self.edges[idx]
            for nxt in self.out_edges.get(edge.node_to, []):
                indegree[nxt] -= 1
                if indegree[nxt] <= 0 and nxt not in seen:
                    queue.append(nxt)

        remaining = [e.index for e in self.edges if e.index not in seen]
        if remaining:
            log.debug("%d troncons dans des boucles (bras, iles) traites en fin d'ordre.", len(remaining))
        return order + remaining

    def upstream_length(self) -> dict[int, float]:
        """Longueur totale du reseau draine en amont de chaque arete (m).

        Proxy de la surface du bassin versant : la loi de Hack lie longueur du
        chevelu et surface drainee de facon suffisamment reguliere pour un
        classement relatif, ce qui est tout ce dont le scoring a besoin.
        """
        accumulated: dict[int, float] = {}
        for idx in self._topological_order():
            edge = self.edges[idx]
            upstream = sum(
                accumulated.get(u, 0.0) + self.edges[u].length
                for u in self.in_edges.get(edge.node_from, [])
            )
            accumulated[idx] = upstream
        return accumulated

    def confluence_nodes(self) -> set[int]:
        """Noeuds ou au moins deux troncons convergent."""
        return {node for node, ins in self.in_edges.items() if len(ins) >= 2}

    def walk_upstream(self, edge_index: int, max_distance_m: float) -> Iterable[tuple[int, float]]:
        """Parcourt l'amont en largeur, en rendant (arete, distance cumulee)."""
        start = self.edges[edge_index]
        queue: deque[tuple[int, float]] = deque()
        for up in self.in_edges.get(start.node_from, []):
            queue.append((up, 0.0))
        visited = {edge_index}

        while queue:
            idx, dist = queue.popleft()
            if idx in visited or dist > max_distance_m:
                continue
            visited.add(idx)
            edge = self.edges[idx]
            yield idx, dist
            new_dist = dist + edge.length
            if new_dist <= max_distance_m:
                for up in self.in_edges.get(edge.node_from, []):
                    if up not in visited:
                        queue.append((up, new_dist))


def build(features: list[dict[str, Any]], snap_m: float = 2.0) -> Network:
    """Construit le reseau a partir de features projetees {geometry, properties}."""
    edges = [
        Edge(index=i, geometry=f["geometry"], props=dict(f.get("properties", {})))
        for i, f in enumerate(features)
    ]
    net = Network(edges, snap_m=snap_m)
    log.info("Reseau : %d troncons, %d noeuds, %d confluences.",
             len(edges), net.n_nodes, len(net.confluence_nodes()))
    return net
