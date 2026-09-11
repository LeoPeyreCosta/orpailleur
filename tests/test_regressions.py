"""Cas qui ont deja casse, et ne doivent plus casser.

Chaque test correspond a une panne constatee sur des donnees reelles. Le banc
d'essai synthetique ne les avait pas vus, parce qu'il fabriquait des donnees
trop propres : geometries en deux dimensions, natures toutes identiques,
largeurs constantes. C'est precisement ce que ces cas corrigent.

Lancement : ./orp  n'expose pas les tests, utiliser
    .venv/bin/python tests/test_regressions.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shapely.geometry import LineString, mapping

from orpailleur.geo import force_2d, reproject
from orpailleur.geom import network, segmentation
from orpailleur.sources.hydro import _NATURES_EXCLUES, _normalise_bdtopo, _parse_width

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


def main() -> int:
    print("=" * 64)
    print("NON-REGRESSION — pannes constatees sur donnees reelles")
    print("=" * 64)
    for cas in (cas_geometries_3d, cas_assemblage_resistant, cas_natures_conservees,
                cas_troncons_fictifs, cas_largeurs):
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
