"""Interface en ligne de commande."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import pipeline
from .config import Config
from .geo import parse_bbox

LOG_FORMAT = "%(levelname)-7s %(message)s"


def _forcer_utf8() -> None:
    """Les noms de cours d'eau de la BD TOPO sont accentues.

    macOS et Linux sont en UTF-8 par defaut, mais la console Windows est
    souvent en cp1252 et leve UnicodeEncodeError sur un simple "Ruisseau de la
    Foret". On force donc l'encodage de sortie plutot que de perdre l'analyse
    au moment de l'affichage.
    """
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orpailleur",
        description="Cible les troncons de cours d'eau propices aux depots d'or alluvionnaire.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Exemples :\n"
            "  orpailleur analyser --bbox 1.30,45.60,1.42,45.68 --sortie front/data/cibles.geojson\n"
            "  orpailleur analyser --bbox 1.30,45.60,1.42,45.68 --sans-geologie\n"
            "  orpailleur verifier-sources --bbox 1.30,45.60,1.42,45.68\n"
        ),
    )
    parser.add_argument("--config", help="fichier de configuration YAML (defaut : config/sources.yml)")
    parser.add_argument("-v", "--verbose", action="store_true", help="journal detaille")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("analyser", help="lance l'analyse sur une emprise")
    run.add_argument("--bbox", required=True, metavar="MINLON,MINLAT,MAXLON,MAXLAT",
                     help="emprise en degres WGS84")
    run.add_argument("--sortie", default="front/data/cibles.geojson", help="fichier GeoJSON produit")
    run.add_argument("--rapport", default=None, help="fiche texte des meilleures cibles")
    run.add_argument("--longueur-troncon", type=float, default=None,
                     help="longueur des troncons en metres (defaut : configuration)")
    run.add_argument("--sans-geologie", action="store_true", help="ignorer les couches BRGM")
    run.add_argument("--sans-altimetrie", action="store_true",
                     help="ignorer le MNT (rapide, mais sans critere de pente)")

    check = sub.add_parser("verifier-sources", help="teste la disponibilite des services distants")
    check.add_argument("--bbox", default="1.30,45.60,1.32,45.62", metavar="MINLON,MINLAT,MAXLON,MAXLAT",
                       help="petite emprise de test")

    diag = sub.add_parser("diagnostic",
                          help="rapport complet des sources, dans un fichier a renvoyer")
    diag.add_argument("--bbox", default="1.190,45.470,1.215,45.490",
                      metavar="MINLON,MINLAT,MAXLON,MAXLAT",
                      help="emprise de test (defaut : Saint-Yrieix-la-Perche, Limousin aurifere)")
    diag.add_argument("--sortie", default="diagnostic.txt", help="fichier de rapport produit")
    diag.add_argument("--sans-analyse", action="store_true",
                      help="se limiter a la joignabilite des services")

    ctrl = sub.add_parser("controler",
                          help="analyse les zones de reference et compare les resultats")
    ctrl.add_argument("--sortie", default="controle.txt", help="rapport comparatif produit")
    ctrl.add_argument("--dossier", default="front/data/controle",
                      help="dossier ou deposer les GeoJSON de chaque zone")
    ctrl.add_argument("--finesse", type=float, default=300.0,
                      help="longueur des troncons en metres (defaut 300 : "
                           "compromis entre duree et detail sur quatre zones)")
    ctrl.add_argument("--rapide", action="store_true",
                      help="troncons de 500 m et pas de sections en travers : "
                           "environ trois fois plus rapide, encaissement neutralise")
    ctrl.add_argument("--zone", action="append", metavar="CLE",
                      help="ne traiter que cette zone (salat, saint-yrieix, gardon, eure) ; "
                           "repetable")

    valid = sub.add_parser("valider",
                           help="confronte le modele aux anciens travaux alluvionnaires connus")
    valid.add_argument("--entree", required=True, help="GeoJSON produit par 'analyser'")
    valid.add_argument("--gites", default=None,
                       help="couche des gites (defaut : <entree>-gites.geojson)")
    valid.add_argument("--temoins", nargs="?", const="", default=None,
                       metavar="CSV",
                       help="confronte aussi le modele aux temoins d'orpaillage "
                            "(defaut : config/temoins_orpaillage.csv). C'est la "
                            "seule verite terrain independante des entrees du modele")
    valid.add_argument("--champ", default="piegeage",
                       choices=["piegeage", "score", "disponibilite"],
                       help="champ evalue. 'piegeage' par defaut : il ne doit rien "
                            "a la geologie, donc l'evaluation n'est pas circulaire")

    terr = sub.add_parser(
        "valider-terrain",
        help="confronte le modele aux temoins d'orpaillage, sur des emprises "
             "derivees de ces temoins")
    terr.add_argument("--sortie", default="terrain.txt", help="fichier de rapport produit")
    terr.add_argument("--dossier", default="front/data/terrain",
                      help="dossier ou deposer les GeoJSON de chaque fenetre")
    terr.add_argument("--temoins", default=None,
                      help="fichier de temoins (defaut : config/temoins_orpaillage.csv)")
    terr.add_argument("--champ", default="score",
                      choices=["score", "piegeage", "disponibilite"],
                      help="champ evalue")
    terr.add_argument("--limite", type=int, default=None, metavar="N",
                      help="n'analyser que les N groupes les plus fournis, pour "
                           "un essai rapide")
    terr.add_argument("--rapide", action="store_true",
                      help="troncons de 500 m et sections en travers desactivees : "
                           "environ trois fois plus rapide")

    rej = sub.add_parser(
        "reponderer",
        help="rejoue une ponderation sur les fenetres deja calculees, sans reseau")
    rej.add_argument("--dossier", default="front/data/terrain",
                     help="dossier des fenetres produites par « valider-terrain »")
    rej.add_argument("--poids", action="append", default=[], metavar="CLE=VALEUR",
                     help="poids a modifier, repetable : --poids confluence=0.20")
    rej.add_argument("--sortie", default="rejeu.txt", help="fichier de rapport produit")
    rej.add_argument("--champ", default="score",
                     choices=["score", "piegeage", "disponibilite",
                              "acces", "pente_locale"],
                     help="champ evalue. « acces » et « pente_locale » sont des "
                          "CONTROLES : ils ne dependent d'aucun poids et servent "
                          "a eprouver une explication concurrente")
    rej.add_argument("--temoins", default=None, help="fichier de temoins")
    rej.add_argument("--contre", default=None, metavar="VARIABLE",
                     choices=["acces", "pente_locale"],
                     help="oppose le modele a une variable brute, temoin par temoin : "
                          "les dix autres criteres apportent-ils quelque chose ?")
    rej.add_argument("--apparie", action="store_true",
                     help="compare chaque temoin aux seuls troncons aussi plats et "
                          "aussi accessibles que lui, ce qui retire ces deux "
                          "explications concurrentes du calcul")
    rej.add_argument("--ablation", action="store_true",
                     help="retire chaque critere a son tour et mesure ce qu'on y "
                          "perd : quel indice porte le signal ?")

    emp = sub.add_parser(
        "emporter",
        help="prepare le fichier leger que l'application de terrain charge sur le telephone")
    emp.add_argument("--entree", action="append", default=[], metavar="ANALYSE.geojson",
                     help="analyse a emporter, repetable : les fenetres voisines sont "
                          "fusionnees et leurs troncons en double ecartes")
    emp.add_argument("--nom", required=True,
                     help="nom de la zone tel qu'il s'affichera sur le telephone")
    emp.add_argument("--sortie", default=None,
                     help="fichier produit (defaut : front/terrain/zones/<nom>.json)")

    sonde = sub.add_parser("sonder",
                           help="explore les couches WFS reellement disponibles et utilisables")
    sonde.add_argument("--sortie", default="sonde.txt", help="fichier de rapport produit")
    return parser


def main(argv: list[str] | None = None) -> int:
    _forcer_utf8()
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format=LOG_FORMAT)

    try:
        cfg = Config.load(args.config)
    except (OSError, ValueError) as exc:
        print(f"Configuration illisible : {exc}", file=sys.stderr)
        return 2

    if args.command == "verifier-sources":
        return _check_sources(cfg, args)
    if args.command == "diagnostic":
        return _diagnostic(cfg, args)
    if args.command == "sonder":
        return _sonder(args)
    if args.command == "valider":
        return _valider(args)
    if args.command == "controler":
        return _controler(cfg, args)
    if args.command == "valider-terrain":
        return _valider_terrain(cfg, args)
    if args.command == "reponderer":
        return _reponderer(cfg, args)
    if args.command == "emporter":
        return _emporter(args)
    return _analyse(cfg, args)


def _emporter(args) -> int:
    from . import emporter

    if not args.entree:
        print("Indiquez au moins une analyse : --entree front/data/xxx.geojson",
              file=sys.stderr)
        return 2
    manquants = [e for e in args.entree if not Path(e).is_file()]
    if manquants:
        print("Analyse introuvable : " + ", ".join(manquants), file=sys.stderr)
        return 2

    try:
        bilan = emporter.emporter(args.entree, args.nom, args.sortie)
    except ValueError as exc:
        print(f"Rien a emporter : {exc}", file=sys.stderr)
        return 1

    print(f"Zone « {args.nom} » prete pour le telephone :")
    print(emporter.resumer(bilan))
    print("\nEnvoyez ce fichier au telephone (AirDrop -> « Enregistrer dans Fichiers »),")
    print("puis, dans l'application de terrain, bloc « Zone » -> « Charger un fichier ».")
    return 0


def _controler(cfg: Config, args) -> int:
    from . import controle

    zones = controle.ZONES
    if args.zone:
        demandees = {z.lower() for z in args.zone}
        zones = [z for z in controle.ZONES if z["cle"] in demandees]
        if not zones:
            connues = ", ".join(z["cle"] for z in controle.ZONES)
            print(f"Zone inconnue. Zones disponibles : {connues}", file=sys.stderr)
            return 2

    finesse = 500.0 if args.rapide else args.finesse
    cfg._data.setdefault("segmentation", {})["segment_length_m"] = finesse
    if args.rapide:
        cfg._data["segmentation"]["sections_en_travers"] = False

    surface = len(zones) * 100
    print(f"Controle sur {len(zones)} zone(s), environ {surface} km2, "
          f"troncons de {finesse:.0f} m.")
    print("Comptez une dizaine de minutes par zone ; --rapide divise ce temps "
          "par trois.\n")

    chemin = controle.executer(cfg, args.sortie, args.dossier, zones)
    print(f"\n{chemin.read_text(encoding='utf-8')}")
    print(f"Rapport ecrit dans : {chemin.resolve()}")
    return 0


def _reponderer(cfg: Config, args) -> int:
    from . import rejeu

    reference = dict(cfg.weights)
    variantes = [("PONDERATION DE REFERENCE", reference)]

    if args.poids:
        variante = dict(reference)
        modifs = []
        for brut in args.poids:
            cle, _, valeur = brut.partition("=")
            cle = cle.strip()
            if cle not in variante:
                connus = ", ".join(sorted(variante))
                print(f"Critere inconnu : « {cle} ». Criteres : {connus}", file=sys.stderr)
                return 2
            try:
                variante[cle] = float(valeur)
            except ValueError:
                print(f"Poids illisible : « {brut} »", file=sys.stderr)
                return 2
            modifs.append(f"{cle} {reference[cle]:.3f} -> {variante[cle]:.3f}")
        variantes.append(("VARIANTE : " + ", ".join(modifs), variante))

    print("Rejeu sur les fenetres deja calculees : aucun appel reseau.")
    print("Quelques secondes, contre pres de deux heures pour une passe complete.\n")
    chemin = rejeu.executer(cfg, args.dossier, args.sortie, variantes,
                            champ=args.champ, fichier_temoins=args.temoins,
                            ablation=args.ablation, apparie=args.apparie,
                            contre=args.contre)
    print(f"\n{chemin.read_text(encoding='utf-8')}")
    print(f"Rapport ecrit dans : {chemin.resolve()}")
    return 0


def _valider_terrain(cfg: Config, args) -> int:
    from . import terrain

    if args.rapide:
        cfg._data.setdefault("segmentation", {})["segment_length_m"] = 500.0
        cfg._data["segmentation"]["sections_en_travers"] = False

    print("Validation sur le terrain : les emprises sont derivees des temoins.")
    print("Comptez deux a quatre minutes par fenetre ; --rapide divise ce temps")
    print("par trois, et --limite N n'en analyse que N.")
    print(f"Le rapport « {args.sortie} » est reecrit apres CHAQUE fenetre : une")
    print("coupure ou un Ctrl-C laisse le resultat partiel sur le disque.\n")

    chemin = terrain.executer(cfg, args.sortie, args.dossier, champ=args.champ,
                              limite=args.limite, fichier_temoins=args.temoins)
    print(f"\n{chemin.read_text(encoding='utf-8')}")
    print(f"Rapport ecrit dans : {chemin.resolve()}")
    return 0


def _valider(args) -> int:
    from . import validation

    entree = Path(args.entree)
    gites = Path(args.gites) if args.gites else entree.with_name(entree.stem + "-gites.geojson")
    if not entree.exists():
        # Les GeoJSON d'analyse ne sont pas versionnes : ils sont volumineux et
        # propres a chaque emprise. Un clone neuf n'en a donc aucun, et c'est
        # la premiere raison pour laquelle ce fichier manque.
        print(f"Fichier de resultats introuvable : {entree}\n\n"
              "Les resultats d'analyse ne sont pas versionnes : un clone neuf\n"
              "n'en contient aucun. Produisez-les d'abord.\n\n"
              "  Une zone de controle, environ trois minutes :\n"
              "      ./orp controler --zone salat --dossier front/data/controle\n\n"
              "  Les quatre zones, environ un quart d'heure :\n"
              "      ./orp controler --sortie controle.txt --dossier front/data/controle\n\n"
              "  Une emprise de votre choix :\n"
              "      ./orp analyser --bbox 1.09,42.95,1.22,43.04 "
              "--sortie front/data/salat.geojson",
              file=sys.stderr)
        return 2
    if not gites.exists():
        print(f"Couche de gites introuvable : {gites}\n"
              "Relancez 'analyser' : elle est produite a cote du fichier principal.",
              file=sys.stderr)
        return 2

    try:
        resultat = validation.evaluer(entree, gites, champ=args.champ)
    except ValueError as exc:
        print(f"Evaluation impossible : {exc}", file=sys.stderr)
        return 1
    print(validation.rendre(resultat))

    if args.temoins is not None:
        print()
        print(_confronter_temoins(entree, args.temoins or None, args.champ))
    return 0


def _confronter_temoins(entree: Path, fichier: str | None, champ: str) -> str:
    """Confronte le modele aux temoins d'orpaillage, seule verite terrain
    independante de ses propres entrees."""
    from . import temoins as tm

    liste = tm.charger(fichier)
    manquants = sum(1 for t in liste if t.lon is None or t.lat is None)
    if manquants:
        print(f"Geocodage de {manquants} temoin(s) a la commune...", file=sys.stderr)
        tm.geocoder(liste)

    segments = tm.charger_segments(entree)
    comptes = tm.rattacher(liste, segments, "EPSG:2154")
    return tm.rendre(tm.evaluer(liste, segments, champ=champ), comptes)


def _sonder(args) -> int:
    from . import sonde

    print("Sondage des services (une a trois minutes, de nombreuses combinaisons)...\n")
    chemin = sonde.executer(args.sortie)
    print(chemin.read_text(encoding="utf-8"))
    print(f"Rapport ecrit dans : {chemin.resolve()}")
    return 0


def _diagnostic(cfg: Config, args) -> int:
    from . import diagnostic

    try:
        bbox = parse_bbox(args.bbox)
    except ValueError as exc:
        print(f"Emprise invalide : {exc}", file=sys.stderr)
        return 2

    print("Diagnostic en cours (peut prendre une a deux minutes)...\n")
    # Le rapport capture lui-meme les messages des modules et les range par
    # etape : on evite seulement le doublon a l'ecran.
    if not args.verbose:
        logging.getLogger("orpailleur").propagate = False
    chemin, echecs = diagnostic.executer(cfg, bbox, args.sortie,
                                         avec_analyse=not args.sans_analyse)
    print(chemin.read_text(encoding="utf-8"))
    print("=" * 78)
    print(f"Rapport ecrit dans : {chemin.resolve()}")
    print("Renvoyez ce fichier tel quel." if echecs
          else "Tout repond correctement.")
    return 0


def _analyse(cfg: Config, args) -> int:
    from . import export

    try:
        bbox = parse_bbox(args.bbox)
    except ValueError as exc:
        print(f"Emprise invalide : {exc}", file=sys.stderr)
        return 2

    if args.longueur_troncon:
        cfg._data.setdefault("segmentation", {})["segment_length_m"] = args.longueur_troncon

    try:
        result = pipeline.run(
            cfg, bbox,
            with_geology=not args.sans_geologie,
            with_elevation=not args.sans_altimetrie,
        )
    except RuntimeError as exc:
        print(f"Analyse interrompue : {exc}", file=sys.stderr)
        return 1

    segments = result["segments"]
    threshold = float(cfg.get("scoring.target_threshold", 0.55))
    export.write(args.sortie, segments, result["projected_crs"], cfg.weights,
                 bbox=bbox, threshold=threshold)
    if args.rapport:
        export.write_report(args.rapport, segments)

    # Couche des gites, a cote du fichier principal : la carte la charge seule.
    chemin_occ = Path(args.sortie).with_name(Path(args.sortie).stem + "-gites.geojson")
    export.write_occurrences(chemin_occ, result["occurrences"], result["projected_crs"])

    _repartition_par_taille(segments)

    best = sorted(segments, key=lambda s: -s.metrics.get("score", 0.0))[:5]
    print(f"\n{len(segments)} troncons analyses. Meilleures cibles :\n")
    for rank, seg in enumerate(best, 1):
        m = seg.metrics
        reasons = ", ".join(c["libelle"].lower() for c in m.get("explication", [])[:2])
        print(f"  {rank}. {seg.props.get('nom') or 'sans nom':<28} score {m['score']:.3f}"
              f"  [{m['intrados']}]  {reasons}")
    print(f"\nCarte : lancer 'node server/server.js' puis ouvrir http://localhost:8080")
    return 0


def _repartition_par_taille(segments) -> None:
    """Score moyen par classe de largeur.

    Un modele calibre sur des ruisseaux peut ecarter les grands cours d'eau
    sans qu'on s'en apercoive, faute de les comparer. Cette ventilation rend le
    biais visible : si une classe s'effondre, c'est la calibration qu'il faut
    interroger, pas la riviere.
    """
    classes = [(0, 2, "moins de 2 m"), (2, 5, "2 a 5 m"),
               (5, 15, "5 a 15 m"), (15, 1e9, "plus de 15 m")]
    lignes = []
    for mini, maxi, libelle in classes:
        lot = [s for s in segments
               if mini <= (s.metrics.get("largeur_estimee_m") or 0) < maxi]
        if not lot:
            continue
        notes = [s.metrics.get("score", 0.0) for s in lot]
        lignes.append((libelle, len(lot), sum(notes) / len(notes), max(notes)))

    if len(lignes) < 2:
        return
    print(f"\n{'Largeur du lit':<16}{'troncons':>10}{'score moyen':>14}{'meilleur':>11}")
    for libelle, nombre, moyenne, sommet in lignes:
        print(f"{libelle:<16}{nombre:>10}{moyenne:>14.3f}{sommet:>11.3f}")


def _check_sources(cfg: Config, args) -> int:
    """Diagnostic : chaque service repond-il, et avec quelle couche ?"""
    import requests

    from .sources import geology as geo_src
    from .sources import wfs
    from .sources.elevation import ElevationClient

    bbox = parse_bbox(args.bbox)
    ok = True

    print("Verification des services distants\n" + "-" * 52)

    # Hydrographie
    conf = cfg.section("sources.hydrography")
    try:
        feats = wfs.fetch(conf["url"], conf["typename"], bbox, version=conf.get("version", "2.0.0"),
                          page_size=50, max_features=50)
        print(f"  [ok]   BD TOPO hydrographie      {len(feats)} entites  ({conf['typename']})")
    except Exception as exc:
        ok = False
        print(f"  [KO]   BD TOPO hydrographie      {type(exc).__name__}: {str(exc)[:110]}")

    # Altimetrie
    try:
        client = ElevationClient(cfg)
        centre = ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
        z = client.elevations([centre])[0]
        if z is None:
            ok = False
            print("  [KO]   Altimetrie RGE ALTI       aucune altitude retournee")
        else:
            print(f"  [ok]   Altimetrie RGE ALTI       {z:.1f} m au centre de l'emprise")
    except Exception as exc:
        ok = False
        print(f"  [KO]   Altimetrie RGE ALTI       {type(exc).__name__}: {str(exc)[:110]}")

    # Geologie
    conf = cfg.section("sources.geology")
    for label, key in (("Formations BRGM", "formation_typenames"), ("Failles BRGM", "fault_typenames")):
        name, feats = wfs.fetch_first_available(
            conf["url"], conf.get(key, []), bbox, version=conf.get("version", "1.1.0"),
            page_size=50, max_features=50)
        if name:
            print(f"  [ok]   {label:<25} {len(feats)} entites  ({name})")
        else:
            print(f"  [--]   {label:<25} aucune couche disponible (score neutralise)")

    print("-" * 52)
    print("Toutes les sources essentielles repondent." if ok
          else "Certaines sources sont indisponibles : voir les messages ci-dessus.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
