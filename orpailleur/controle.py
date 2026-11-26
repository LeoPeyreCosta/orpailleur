"""Passage du modele sur des zones dont la teneur en or est connue.

L'interet n'est pas dans les quatre analyses prises separement mais dans leur
comparaison. Le score etant absolu et non relatif a l'emprise, les zones se
confrontent directement -- et c'est la seule facon de savoir si le modele
discrimine, ou s'il se contente de bien noter tout ce qu'on lui donne.

La zone sterile porte l'essentiel de la demonstration. Un modele qui note bien
la ou il y a de l'or n'est pas valide tant qu'il n'a pas montre qu'il rejette
la ou il n'y en a pas.
"""

from __future__ import annotations

import datetime
import logging
import time
import traceback
from pathlib import Path
from typing import Any

from . import export, pipeline, validation, version_du_code
from .geo import parse_bbox

log = logging.getLogger(__name__)
LARGEUR = 78

ZONES: list[dict[str, Any]] = [
    {
        "cle": "salat",
        "nom": "Le Salat, Saint-Girons (Ariege)",
        "bbox": "1.09,42.95,1.22,43.04",
        "attendu": "riche",
        "connu": "Principale riviere aurifere du departement avec l'Ariege. "
                 "Orpaillage atteste depuis l'Antiquite gallo-romaine, actif "
                 "jusqu'au XVIIe siecle.",
        "epreuve": "Le cours principal doit marquer, pas seulement ses affluents : "
                   "c'est ici que se verifie la correction du biais d'echelle.",
    },
    {
        "cle": "saint-yrieix",
        "nom": "Saint-Yrieix-la-Perche et l'Isle (Haute-Vienne, Dordogne)",
        # Jusqu'au 26/11/2026 : 1.14,45.44,1.27,45.52. Cette emprise passait au
        # sud du district et laissait dehors Laurieras, Le Bourneix et Cheni,
        # qu'elle citait pourtant. Celle-ci est aussi l'emprise de la
        # demonstration en ligne.
        "bbox": "1.04,45.48,1.26,45.58",
        "attendu": "riche",
        "connu": "District aurifere majeur du Limousin : Laurieras, Le Bourneix, "
                 "Cheni, traverse par l'Isle de Jumilhac-le-Grand au Chalard. "
                 "Gisements filoniens, non alluvionnaires.",
        "epreuve": "Sources primaires partout, donc disponibilite elevee : le "
                   "classement se joue sur la seule geomorphologie.",
    },
    {
        "cle": "gardon",
        "nom": "Le Gardon d'Anduze (Gard)",
        "bbox": "3.95,44.03,4.07,44.11",
        "attendu": "moyen",
        "connu": "Riviere cevenole d'orpaillage de loisir, drainant le socle des "
                 "Cevennes. Regime mediterraneen a crues violentes.",
        "epreuve": "Contraste attendu entre gorges amont, qui evacuent, et "
                   "elargissements aval, qui deposent : teste l'encaissement.",
    },
    {
        "cle": "eure",
        "nom": "L'Eure a Chartres (Beauce) — ZONE STERILE",
        "bbox": "1.42,48.40,1.55,48.49",
        "attendu": "sterile",
        "connu": "Bassin parisien, craie et calcaires. Aucun socle, aucun filon "
                 "possible, aucun gite recense. Il n'y a pas d'or, et il ne peut "
                 "pas y en avoir.",
        "epreuve": "TEST DECISIF. Les scores doivent s'effondrer quelle que soit "
                   "la beaute des meandres. Des cibles ici signifieraient que le "
                   "modele detecte de jolies rivieres, pas des rivieres auriferes.",
    },
]


class Collecteur(logging.Handler):
    """Capture les avertissements pour les verser au rapport."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.messages.append(f"{record.levelname[:4]} {record.getMessage()[:200]}")
        except Exception:  # noqa: BLE001 - un journal ne doit rien faire echouer
            pass

    def drainer(self) -> list[str]:
        messages, self.messages = self.messages, []
        return messages


def _statistiques(segments) -> dict[str, Any]:
    notes = [s.metrics.get("score", 0.0) for s in segments]
    if not notes:
        return {"nb": 0}
    tries = sorted(notes)
    piegeages = [s.metrics.get("piegeage") for s in segments if s.metrics.get("piegeage") is not None]
    dispos = [s.metrics.get("disponibilite") for s in segments if s.metrics.get("disponibilite") is not None]

    classes: dict[str, list[float]] = {}
    for seg in segments:
        largeur = seg.metrics.get("largeur_estimee_m") or 0
        cle = ("moins de 2 m" if largeur < 2 else "2 a 5 m" if largeur < 5
               else "5 a 15 m" if largeur < 15 else "plus de 15 m")
        classes.setdefault(cle, []).append(seg.metrics.get("score", 0.0))

    # Deciles : c'est la distribution, et non une moyenne, qui dit ou placer
    # le seuil de cible. Une moyenne basse peut cacher une poignee d'excellents
    # troncons, qui sont precisement ce qu'on cherche.
    deciles = [tries[min(len(tries) - 1, int(len(tries) * q))] for q in
               (0.5, 0.75, 0.9, 0.95, 0.99)]

    indices: dict[str, list[float]] = {}
    for seg in segments:
        indices.setdefault(seg.props.get("indice_amont") or "aucun indice amont",
                           []).append(seg.metrics.get("score", 0.0))

    return {
        "nb": len(notes),
        "notes": tries,
        "indices": {k: (len(v), sum(v) / len(v)) for k, v in indices.items()},
        "deciles": deciles,
        "moyenne": sum(notes) / len(notes),
        "mediane": tries[len(tries) // 2],
        "maximum": max(notes),
        "piegeage": sum(piegeages) / len(piegeages) if piegeages else None,
        "disponibilite": sum(dispos) / len(dispos) if dispos else None,
        "classes": {k: (len(v), sum(v) / len(v), max(v)) for k, v in classes.items()},
    }


def _analyser_zone(cfg, zone, dossier: Path, collecteur) -> dict[str, Any]:
    bbox = parse_bbox(zone["bbox"])
    debut = time.time()
    fiche: dict[str, Any] = {"zone": zone}

    try:
        resultat = pipeline.run(cfg, bbox)
    except Exception as exc:  # noqa: BLE001 - une zone en echec ne doit pas
        fiche["echec"] = f"{type(exc).__name__}: {exc}"   # arreter les autres
        fiche["trace"] = traceback.format_exc().splitlines()[-8:]
        fiche["journal"] = collecteur.drainer()
        return fiche

    segments = resultat["segments"]
    sortie = dossier / f"{zone['cle']}.geojson"
    seuil = float(cfg.get("scoring.target_threshold", 0.55))
    export.write(sortie, segments, resultat["projected_crs"], cfg.weights,
                 bbox=bbox, threshold=seuil)
    export.write_report(dossier / f"{zone['cle']}.txt", segments)
    chemin_gites = export.write_occurrences(
        dossier / f"{zone['cle']}-gites.geojson", resultat["occurrences"],
        resultat["projected_crs"])

    fiche.update({
        "duree": round(time.time() - debut),
        "stats": _statistiques(segments),
        "seuil": seuil,
        "cibles": sum(1 for s in segments if s.metrics.get("score", 0.0) >= seuil),
        "n_occurrences": resultat.get("n_occurrences", 0),
        "n_occurrences_or": resultat.get("n_occurrences_or", 0),
        "n_formations": resultat.get("n_formations", 0),
        "n_bassins": resultat.get("n_bassins", 0),
        "n_analyses_geochimie": resultat.get("n_analyses_geochimie", 0),
        "n_analyses_brutes": resultat.get("n_analyses_brutes", 0),
        "rattachement_geochimie": resultat.get("rattachement_geochimie", (0, 0, 0, 0)),
        "fond_geochimique": resultat.get("fond_geochimique"),
        "n_aretes_anomalie": resultat.get("n_aretes_anomalie", 0),
        "n_tetes": resultat.get("n_tetes", 0),
        "n_contexte": resultat.get("n_contexte", 0),
        "meilleures": sorted(segments, key=lambda s: -s.metrics.get("score", 0.0))[:5],
        "journal": collecteur.drainer(),
    })

    if chemin_gites:
        try:
            fiche["validation"] = validation.evaluer(sortie, chemin_gites)
        except (ValueError, OSError) as exc:
            fiche["validation_echec"] = str(exc)[:160]
    return fiche


def _rendre_zone(lignes: list[str], fiche: dict[str, Any]) -> None:
    zone = fiche["zone"]
    lignes += ["", "=" * LARGEUR, zone["nom"], "=" * LARGEUR,
               f"  emprise  {zone['bbox']}",
               f"  connu    {zone['connu']}",
               f"  epreuve  {zone['epreuve']}", ""]

    if "echec" in fiche:
        lignes.append(f"  ECHEC : {fiche['echec']}")
        for ligne in fiche.get("trace", []):
            lignes.append(f"    {ligne}")
        for message in fiche.get("journal", [])[:10]:
            lignes.append(f"    {message}")
        return

    s = fiche["stats"]
    lignes += [
        f"  {s['nb']} troncons analyses en {fiche['duree']} s",
        f"  score   moyen {s['moyenne']:.3f}   median {s['mediane']:.3f}   max {s['maximum']:.3f}",
        f"  facteurs  piegeage {s['piegeage']:.3f}"
        f"   disponibilite {'%.3f' % s['disponibilite'] if s['disponibilite'] is not None else 'inconnue'}",
        f"  {fiche['cibles']} cible(s) au-dessus de {fiche['seuil']}",
        f"  distribution  median {s['deciles'][0]:.3f}   3e quartile {s['deciles'][1]:.3f}"
        f"   9e decile {s['deciles'][2]:.3f}   95e {s['deciles'][3]:.3f}   99e {s['deciles'][4]:.3f}",
        f"  geologie sur l'emprise de contexte : {fiche['n_formations']} formation(s), "
        f"{fiche['n_occurrences']} occurrence(s) dont {fiche['n_occurrences_or']} aurifere(s)",
        f"  amont regional greffe sur {fiche.get('n_contexte', 0)} tete(s) de reseau "
        f"sur {fiche.get('n_tetes', 0)}"
        f"  ({fiche.get('n_bassins', 0)} bassin(s) versant(s) disponible(s))",
        f"  geochimie : {fiche.get('n_analyses_brutes', 0)} analyse(s) sur "
        f"{fiche.get('n_analyses_geochimie', 0)} station(s), "
        f"fond {('%.1f mg/kg' % fiche['fond_geochimique']) if fiche.get('fond_geochimique') else 'inconnu'}"
        f", {fiche.get('n_aretes_anomalie', 0)} troncon(s) renseigne(s)",
        "    dont %d rattachee(s) au reseau et %d anomale(s) ; %d hors de l'emprise "
        "du reseau, %d dedans mais a plus de 300 m d'un cours d'eau"
        % fiche.get("rattachement_geochimie", (0, 0, 0, 0)),
        "",
        "  Repartition par classe de largeur :",
        f"    {'largeur':<16}{'troncons':>10}{'score moyen':>14}{'meilleur':>11}",
    ]
    for cle in ("moins de 2 m", "2 a 5 m", "5 a 15 m", "plus de 15 m"):
        if cle in s["classes"]:
            nb, moy, mx = s["classes"][cle]
            lignes.append(f"    {cle:<16}{nb:>10}{moy:>14.3f}{mx:>11.3f}")

    indices = sorted(s.get("indices", {}).items(), key=lambda kv: -kv[1][0])
    if indices:
        lignes += ["", "  Ce qui porte la disponibilite :",
                   f"    {'indice amont':<46}{'troncons':>10}{'score moyen':>14}"]
        for nom, (nb, moyenne) in indices[:8]:
            lignes.append(f"    {nom[:46]:<46}{nb:>10}{moyenne:>14.3f}")

    lignes += ["", "  Meilleures cibles :"]
    for rang, seg in enumerate(fiche["meilleures"], 1):
        m = seg.metrics
        nom = (seg.props.get("nom") or "sans nom")[:30]
        indice = seg.props.get("indice_amont") or "aucun indice amont"
        lignes.append(f"    {rang}. {m['score']:.3f}  {nom:<30} {indice}")

    if "validation" in fiche:
        lignes.append("")
        for ligne in validation.rendre(fiche["validation"]).split("\n"):
            lignes.append(f"  {ligne}" if ligne else "")
    elif "validation_echec" in fiche:
        lignes.append(f"\n  Validation impossible : {fiche['validation_echec']}")

    if fiche.get("journal"):
        lignes.append("")
        lignes.append("  -- journal --")
        for message in fiche["journal"][:12]:
            lignes.append(f"     {message}")


def _synthese(lignes: list[str], fiches: list[dict[str, Any]]) -> None:
    lignes += ["", "=" * LARGEUR, "SYNTHESE COMPARATIVE".center(LARGEUR), "=" * LARGEUR,
               "",
               "Le score est absolu, non relatif a l'emprise : ces colonnes se",
               "comparent directement d'une zone a l'autre.", "",
               f"  {'zone':<14}{'attendu':>9}{'troncons':>10}{'moyen':>8}{'max':>7}"
               f"{'cibles':>8}{'dispo':>8}{'piege':>8}"]

    reussies = [f for f in fiches if "stats" in f]
    for fiche in reussies:
        s, z = fiche["stats"], fiche["zone"]
        dispo = f"{s['disponibilite']:.3f}" if s["disponibilite"] is not None else "n/d"
        lignes.append(f"  {z['cle']:<14}{z['attendu']:>9}{s['nb']:>10}{s['moyenne']:>8.3f}"
                      f"{s['maximum']:>7.3f}{fiche['cibles']:>8}{dispo:>8}{s['piegeage']:>8.3f}")
    for fiche in fiches:
        if "echec" in fiche:
            lignes.append(f"  {fiche['zone']['cle']:<14}{fiche['zone']['attendu']:>9}{'ECHEC':>10}")
    lignes.append("")
    for fiche in fiches:
        lignes.append(f"  {fiche['zone']['cle']:<14}{fiche['zone']['nom']}")

    lignes += ["", "  Distribution des scores, pour regler le seuil de cible :",
               f"  {'zone':<14}{'median':>9}{'3e quart.':>11}{'9e dec.':>9}{'95e':>8}{'99e':>8}{'max':>8}"]
    for fiche in reussies:
        s, z = fiche["stats"], fiche["zone"]
        d = s["deciles"]
        lignes.append(f"  {z['cle']:<14}{d[0]:>9.3f}{d[1]:>11.3f}{d[2]:>9.3f}"
                      f"{d[3]:>8.3f}{d[4]:>8.3f}{s['maximum']:>8.3f}")

    lignes += ["", "-" * LARGEUR, "VERDICT", "-" * LARGEUR]

    sterile = next((f for f in reussies if f["zone"]["attendu"] == "sterile"), None)
    riches = [f for f in reussies if f["zone"]["attendu"] == "riche"]

    if not sterile or not riches:
        lignes.append("  Comparaison impossible : il manque la zone sterile ou les zones riches.")
        return

    moy_sterile = sterile["stats"]["moyenne"]
    moy_riches = sum(f["stats"]["moyenne"] for f in riches) / len(riches)
    rapport = moy_riches / moy_sterile if moy_sterile > 0 else float("inf")

    lignes += [
        f"  Score moyen des zones auriferes  : {moy_riches:.3f}",
        f"  Score moyen de la zone sterile   : {moy_sterile:.3f}",
        f"  Rapport                          : {rapport:.1f}x",
        "",
    ]
    if sterile["cibles"] > 0:
        lignes += [
            f"  ECHEC : {sterile['cibles']} cible(s) au-dessus du seuil sur la craie du",
            "  Bassin parisien, ou il ne peut pas y avoir d'or. Le modele detecte",
            "  de jolies rivieres, pas des rivieres auriferes.",
        ]
    elif rapport < 2.0:
        lignes += [
            "  INSUFFISANT : la zone sterile n'est pas assez ecartee des zones",
            "  auriferes. Le modele discrimine mal ; regarder lequel des deux",
            "  facteurs ne joue pas son role.",
        ]
    else:
        lignes += [
            "  Le modele rejette la zone sterile et ne lui trouve aucune cible.",
            f"  Il separe les zones auriferes d'un facteur {rapport:.1f}.",
        ]

    # Seuil conseille. Il se lit sur la zone sterile et sur elle seule : son
    # maximum est le plafond des faux positifs du modele, puisqu'il ne peut pas
    # y avoir d'or dans la craie. Le caler sur les zones auriferes reviendrait
    # a se donner raison.
    plafond = sterile["stats"]["maximum"]
    conseil = round(plafond * 1.5, 2)
    seuil_actuel = reussies[0]["seuil"]
    lignes += ["",
               f"  Seuil de cible conseille : {conseil:.2f}",
               f"  Maximum de la zone sterile {plafond:.3f}, majore de moitie.",
               f"  Seuil actuellement configure : {seuil_actuel:.2f}"
               + ("  -- a corriger dans config/sources.yml"
                  if abs(seuil_actuel - conseil) > 0.02 else ""),
               "",
               "  Ce que ce seuil donnerait :"]
    for fiche in reussies:
        notes = fiche["stats"]["notes"]
        retenus = sum(1 for v in notes if v >= conseil)
        part = 100.0 * retenus / len(notes) if notes else 0.0
        lignes.append(f"    {fiche['zone']['cle']:<14}{fiche['zone']['attendu']:>9}"
                      f"{retenus:>6} cible(s) sur {len(notes):<6} ({part:.1f} %)")

    dispo_sterile = sterile["stats"]["disponibilite"]
    piege_sterile = sterile["stats"]["piegeage"]
    if dispo_sterile is not None:
        lignes += ["",
                   f"  Zone sterile : disponibilite {dispo_sterile:.3f}, "
                   f"piegeage {piege_sterile:.3f}",
                   "",
                   "  C'est bien la disponibilite qui doit s'effondrer, et non le",
                   "  piegeage : l'Eure a de beaux meandres, sa geometrie n'a aucune",
                   "  raison d'etre mauvaise. Le score final vaut piegeage x (0,12 +",
                   "  0,88 x disponibilite), de sorte qu'une disponibilite nulle laisse",
                   "  subsister 12 % du piegeage -- l'inventaire des gites etant",
                   "  incomplet, l'absence d'indice recense n'est pas une preuve."]
        if piege_sterile < dispo_sterile:
            lignes += ["",
                       "  ANOMALIE : le piegeage y est plus bas que la disponibilite.",
                       "  La zone est ecartee pour de mauvaises raisons -- sa geometrie",
                       "  plutot que sa geologie -- et la demonstration ne vaut rien."]


def executer(cfg, chemin: str | Path, dossier_sorties: str | Path,
             zones: list[dict] | None = None) -> Path:
    """Analyse chaque zone, puis redige le rapport comparatif."""
    dossier = Path(dossier_sorties)
    dossier.mkdir(parents=True, exist_ok=True)

    collecteur = Collecteur()
    journal = logging.getLogger("orpailleur")
    journal.addHandler(collecteur)

    lignes = ["=" * LARGEUR, "CONTROLE SUR ZONES CONNUES".center(LARGEUR), "=" * LARGEUR,
              f"  code {version_du_code()}   "
              f"passage du {datetime.datetime.now():%d/%m/%Y a %Hh%M}",
              "", "Quatre emprises dont la teneur en or est documentee. L'interet est",
              "dans leur comparaison, non dans chaque analyse prise a part.", ""]

    fiches = []
    try:
        for i, zone in enumerate(zones or ZONES, 1):
            print(f"  [{i}/{len(zones or ZONES)}] {zone['nom']}...", flush=True)
            fiche = _analyser_zone(cfg, zone, dossier, collecteur)
            fiches.append(fiche)
            etat = "ECHEC" if "echec" in fiche else f"{fiche['stats']['nb']} troncons, {fiche['duree']} s"
            print(f"        {etat}", flush=True)
            _rendre_zone(lignes, fiche)
    finally:
        journal.removeHandler(collecteur)

    _synthese(lignes, fiches)
    lignes += ["", "=" * LARGEUR,
               "Rapport a renvoyer tel quel. Les GeoJSON de chaque zone sont dans",
               f"{dossier}, et s'ouvrent depuis la carte.", ""]

    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin
