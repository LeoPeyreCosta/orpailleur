"""Banc d'essai hors ligne : terrain synthetique -> pipeline complet -> GeoJSON.

Valide la chaine de traitement sans dependre des services distants.

Le terrain reproduit une configuration classiquement aurifere du Limousin :
un bief amont raide entaillant des micaschistes a filons de quartz, une rupture
de pente marquee, puis un bief aval calme meandriforme sur alluvions.

Ce reseau est FICTIF. Il a longtemps servi de demonstration a la carte, ou il
s'affichait par-dessus le vrai fond IGN sans suivre aucun cours d'eau : c'etait
trompeur. La demonstration est desormais une analyse reelle
(front/data/demo.geojson), et ce banc ecrit sa sortie a part, dans
tests/sortie/, hors du dossier que la carte affiche.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shapely.geometry import LineString, Point, Polygon, mapping

from orpailleur import export, pipeline
from orpailleur.config import Config
from orpailleur.geo import reproject
from orpailleur.sources import geology as geo_src
from orpailleur.sources import gites as gites_src
from orpailleur.sources import hydro as hydro_src

L93 = "EPSG:2154"
WGS = "EPSG:4326"

# Ancrage pres de Saint-Yrieix-la-Perche (Limousin), district aurifere connu.
X0, Y0 = 559704.0, 6491877.0

# Rupture de pente a 2500 m de la source : 3,5 % en amont, 0,4 % en aval.
BREAK_M = 2500.0
SLOPE_UP, SLOPE_DOWN = 0.035, 0.004
Z_SOURCE = 480.0


def terrain_elevation(distance_along_m: float) -> float:
    """Profil en long theorique du drain principal."""
    if distance_along_m <= BREAK_M:
        return Z_SOURCE - SLOPE_UP * distance_along_m
    return Z_SOURCE - SLOPE_UP * BREAK_M - SLOPE_DOWN * (distance_along_m - BREAK_M)


def main_stem() -> LineString:
    """Drain principal : rectiligne en amont, meandriforme en aval."""
    pts = []
    for d in range(0, 6001, 25):
        if d <= BREAK_M:
            amplitude, wavelength = 6.0, 400.0     # bief raide, peu sinueux
        else:
            amplitude, wavelength = 55.0, 320.0    # bief calme, meandres marques
        pts.append((X0 + amplitude * math.sin(2 * math.pi * d / wavelength), Y0 - d))
    return LineString(pts)


def tributary(join_distance: float, side: int, length: float = 900.0) -> LineString:
    """Affluent rejoignant le drain principal a l'abscisse donnee."""
    stem = main_stem()
    junction = stem.interpolate(join_distance)
    pts = [(junction.x + side * length * (1 - t) ** 1.2,
            junction.y + length * 0.55 * (1 - t)) for t in [i / 20 for i in range(21)]]
    return LineString(pts)


def synthetic_network():
    """Features brutes en WGS84, telles que les renverrait la BD TOPO.

    Le drain principal est livre en deux troncons de largeurs differentes : un
    cours d'eau s'elargit vers l'aval, et la BD TOPO le decoupe en consequence.
    C'est ce que le critere d'elargissement doit savoir lire.
    """
    stem = main_stem()
    coupure = stem.project(stem.interpolate(BREAK_M))
    amont = LineString([stem.interpolate(d) for d in range(0, int(coupure) + 1, 25)])
    aval = LineString([stem.interpolate(d) for d in range(int(coupure), int(stem.length) + 1, 25)])

    parts = [
        (amont, {"nom": "Ruisseau des Sagnes", "largeur_m": 2.5}),
        (aval, {"nom": "Ruisseau des Sagnes", "largeur_m": 7.0}),
        (tributary(3200.0, -1), {"nom": "Ruisseau du Puy", "largeur_m": 2.0}),
        (tributary(4600.0, +1, 700.0), {"nom": "Ruisseau de la Combe", "largeur_m": 1.8}),
    ]
    feats = []
    for i, (geom, props) in enumerate(parts):
        feats.append({
            "geometry": mapping(reproject(geom, L93, WGS)),
            "properties": {"source": "SYNTHETIQUE", "id": f"demo-{i}",
                           "regime": "permanent", "strahler": None, **props},
        })
    return feats


class FakeElevation:
    """MNT synthetique : profil theorique + bruit deterministe."""

    def __init__(self, cfg=None):
        self.calls = 0

    def _z(self, lon: float, lat: float) -> float:
        """Vallee encaissee dont le fond suit le cours d'eau.

        Le fond de vallee fait une douzaine de metres de part et d'autre du
        lit, au-dela de quoi le terrain se releve a 25 % -- configuration
        courante d'un ruisseau limousin entaillant le socle.

        La distance au versant se mesure depuis le trace lui-meme, non depuis
        un axe rectiligne : une vallee dont le fond ne suivrait pas sa riviere
        ferait grimper le lit a flanc de coteau des le premier meandre, et le
        profil en long deviendrait absurde.
        """
        x, y = reproject(LineString([(lon, lat), (lon, lat + 1e-6)]), WGS, L93).coords[0]
        point = Point(x, y)
        axe = self._axe()
        distance = axe.project(point)
        ecart = point.distance(axe)
        noise = 0.35 * math.sin(x * 0.05) * math.cos(y * 0.03)
        versant = max(0.0, ecart - 12.0) * 0.25
        return terrain_elevation(distance) + noise + versant

    def _axe(self):
        """Trace du drain principal, mis en cache : il sert a chaque sondage."""
        if not hasattr(self, "_cache_axe"):
            self._cache_axe = main_stem()
        return self._cache_axe

    def elevations(self, points):
        self.calls += len(points)
        return [self._z(lon, lat) for lon, lat in points]

    def bilan(self) -> str:
        return f"Altimetrie synthetique : {self.calls} points evalues."

    def profile_along(self, line, projected_crs, step_m):
        length = line.length
        n = max(2, int(length // step_m) + 1)
        distances = [length * i / (n - 1) for i in range(n)]
        pts = [line.interpolate(d) for d in distances]
        from orpailleur.geo import transformer
        tr = transformer(projected_crs, WGS)
        return distances, self.elevations([tr.transform(p.x, p.y) for p in pts])


def synthetic_geology(cfg, bbox, projected_crs):
    """Micaschistes a quartz en tete de bassin, alluvions dans la vallee aval."""
    amont = Polygon([(X0 - 2500, Y0 + 500), (X0 + 2500, Y0 + 500),
                     (X0 + 2500, Y0 - BREAK_M), (X0 - 2500, Y0 - BREAK_M)])
    alluvions = Polygon([(X0 - 400, Y0 - BREAK_M), (X0 + 400, Y0 - BREAK_M),
                         (X0 + 400, Y0 - 6200), (X0 - 400, Y0 - 6200)])
    return geo_src.GeologyLayer(
        [amont, alluvions],
        ["Micaschistes a deux micas, filons de quartz a sulfures", "Alluvions recentes Fz, sables et graviers"],
        ["source_forte", "placer"],
    )


def synthetic_faults(cfg, bbox, projected_crs):
    return geo_src.FaultLayer([LineString([(X0 - 3000, Y0 - 2400), (X0 + 3000, Y0 - 2600)])])


def synthetic_surfaces(cfg, bbox, projected_crs):
    """Lit large en aval, et une retenue barrant le cours d'eau.

    La retenue sert a eprouver la disqualification : un troncon noye doit
    chuter quelles que soient ses qualites geometriques.
    """
    from shapely.geometry import Polygon
    from orpailleur.sources.surfaces import SurfacesEau

    stem = main_stem()
    lit = stem.buffer(3.5)                      # 7 m de large sur tout le trace
    centre = stem.interpolate(5200.0)
    retenue = Polygon([(centre.x - 45, centre.y - 120), (centre.x + 45, centre.y - 120),
                       (centre.x + 45, centre.y + 120), (centre.x - 45, centre.y + 120)])
    return SurfacesEau([lit, retenue], ["Ecoulement naturel", "Retenue"])


def synthetic_acces(cfg, bbox, projected_crs):
    """Une route longeant la vallee a 250 m a l'est."""
    from orpailleur.sources.acces import ReseauRoutier
    route = LineString([(X0 + 250, Y0 + 200), (X0 + 250, Y0 - 6500)])
    return ReseauRoutier([route], ["Route à 1 chaussée D704"])


def synthetic_occurrences(cfg, bbox, projected_crs):
    """Une ancienne mine d'or sur le versant du bief amont."""
    from shapely.geometry import Point
    stem = main_stem()
    # Deux sources primaires sur les versants, et un ancien travail
    # alluvionnaire dans le bief aval : ce dernier sert de temoin a la
    # validation, jamais d'entree au calcul.
    travail = stem.interpolate(4200.0)
    return gites_src.OccurrenceLayer(
        [Point(X0 + 700, Y0 - 1200), Point(X0 - 900, Y0 - 5200),
         Point(travail.x + 25, travail.y)],
        ["mine_or", "gite_autre", "mine_or"],
        ["nom_gite=Mine du Chalard | c_substance=Au",
         "nom_gite=Indice des Combes | c_substance=Pb, Zn",
         "nom_gite=Sagnes aval | c_substance=Au"],
        [
            {"nom_gite": "Mine du Chalard", "c_substance": "Au", "c_type": "3",
             "c_morpho": "20", "c_statut": "2", "taille": "2", "production": "8",
             "unite": "t", "id_site": "87A0012"},
            {"nom_gite": "Indice des Combes", "c_substance": "Pb, Zn",
             "c_type": "4", "c_morpho": "1", "c_statut": "3", "id_site": "87A0044"},
            {"nom_gite": "Sagnes aval", "c_substance": "Au", "c_type": "6",
             "c_morpho": "22", "c_statut": "2", "id_site": "87A0091"},
        ],
    )


def run() -> int:
    hydro_src.fetch_network = lambda cfg, bbox: synthetic_network()
    pipeline.ElevationClient = FakeElevation
    geo_src.fetch_formations = synthetic_geology
    geo_src.fetch_faults = synthetic_faults
    gites_src.fetch = synthetic_occurrences
    pipeline.gites_src.fetch = synthetic_occurrences
    pipeline.surf_src.fetch = synthetic_surfaces
    pipeline.acces_src.fetch = synthetic_acces

    cfg = Config.load()
    bbox = (1.14, 45.44, 1.27, 45.52)
    result = pipeline.run(cfg, bbox)
    segments = result["segments"]

    out = Path(__file__).resolve().parent / "sortie" / "synthetique.geojson"
    export.write(out, segments, result["projected_crs"], cfg.weights, bbox=bbox,
                 threshold=float(cfg.get("scoring.target_threshold", 0.55)))
    export.write_occurrences(out.with_name("synthetique-gites.geojson"),
                             result["occurrences"], result["projected_crs"])

    ordered = sorted(segments, key=lambda s: -s.metrics["score"])
    print(f"\n{len(segments)} troncons analyses, ecrits dans {out}\n")
    print(f"{'#':>3} {'score':>6} {'nom':<24} {'intrados':>13} {'pente':>8} {'critere dominant':<24}")
    print("-" * 88)
    for i, seg in enumerate(ordered[:12], 1):
        m = seg.metrics
        top = m["explication"][0]["libelle"] if m["explication"] else "-"
        pente = f"{m['pente_locale']*100:.2f}%" if m["pente_locale"] is not None else "n/a"
        print(f"{i:>3} {m['score']:>6.3f} {(seg.props.get('nom') or '')[:24]:<24} "
              f"{m['intrados']:>13} {pente:>8} {top:<24}")

    # Controle de coherence : le bief aval doit dominer le bief amont raide.
    amont = [s for s in segments if s.metrics.get("altitude_m") and s.metrics["altitude_m"] > 400]
    aval = [s for s in segments if s.metrics.get("altitude_m") and s.metrics["altitude_m"] < 390]
    if amont and aval:
        ma = sum(s.metrics["score"] for s in amont) / len(amont)
        mv = sum(s.metrics["score"] for s in aval) / len(aval)
        print(f"\nScore moyen bief amont raide (>400 m) : {ma:.3f}  ({len(amont)} troncons)")
        print(f"Score moyen bief aval calme  (<390 m) : {mv:.3f}  ({len(aval)} troncons)")
        print("Coherence :", "OK, le bief depositionnel domine" if mv > ma else "ANOMALIE, a investiguer")
    return 0


if __name__ == "__main__":
    sys.exit(run())
