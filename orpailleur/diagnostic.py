"""Diagnostic complet des sources distantes, ecrit dans un seul fichier.

Objectif : produire un rapport auto-suffisant, copiable tel quel, qui permette
de corriger la configuration sans aller-retour. En particulier, quand un nom de
couche WFS ne repond pas, le rapport liste les couches que le service publie
reellement -- c'est presque toujours la que se trouve la reponse.
"""

from __future__ import annotations

import logging
import platform
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

LARGEUR = 78


class Collecteur(logging.Handler):
    """Detourne les messages des modules vers le rapport.

    Les assourdir pour garder une sortie propre revenait a jeter la seule
    information utile : le motif exact de chaque echec. On les capture donc au
    lieu de les taire.
    """

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.messages.append(f"{record.levelname[:4]} {record.getMessage()}")
        except Exception:  # noqa: BLE001 - un journal ne doit jamais faire echouer
            pass

    def drainer(self) -> list[str]:
        messages, self.messages = self.messages, []
        return messages


class Rapport:
    def __init__(self):
        self.lignes: list[str] = []
        self.echecs = 0

    def titre(self, texte: str) -> None:
        self.lignes += ["", texte, "-" * LARGEUR]

    def ligne(self, texte: str = "") -> None:
        self.lignes.append(texte)

    def resultat(self, ok: bool, libelle: str, detail: str = "") -> None:
        if not ok:
            self.echecs += 1
        marque = "[ok]" if ok else "[KO]"
        self.lignes.append(f"  {marque} {libelle}" + (f" : {detail}" if detail else ""))

    def journal(self, messages: list[str]) -> None:
        """Verse les messages captures pendant l'etape qui vient de s'achever."""
        if not messages:
            return
        self.lignes.append("     -- journal --")
        for message in messages[:14]:
            for i, morceau in enumerate(message.split("\n")):
                prefixe = "     " if i else "     "
                self.lignes.append(f"{prefixe}{morceau[:260]}")
        if len(messages) > 14:
            self.lignes.append(f"     ... {len(messages) - 14} message(s) supplementaire(s)")

    def texte(self) -> str:
        return "\n".join(self.lignes) + "\n"


def _environnement(rapport: Rapport, cfg) -> None:
    rapport.titre("ENVIRONNEMENT")
    rapport.ligne(f"  date            {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    rapport.ligne(f"  systeme         {platform.platform()}")
    rapport.ligne(f"  python          {sys.version.split()[0]}")
    for module in ("requests", "shapely", "pyproj", "numpy", "yaml"):
        try:
            paquet = __import__(module)
            rapport.ligne(f"  {module:<15} {getattr(paquet, '__version__', 'inconnu')}")
        except ImportError:
            rapport.ligne(f"  {module:<15} ABSENT")
    proxy = any(v for v in (
        __import__("os").environ.get("HTTPS_PROXY"),
        __import__("os").environ.get("https_proxy"),
    ))
    rapport.ligne(f"  proxy HTTPS     {'defini' if proxy else 'aucun'}")


def _hydrographie(rapport: Rapport, cfg, bbox) -> None:
    from .sources import wfs

    conf = cfg.section("sources.hydrography")
    rapport.titre("1. HYDROGRAPHIE (BD TOPO / Geoplateforme)")
    rapport.ligne(f"  service         {conf['url']}")
    rapport.ligne(f"  couche          {conf['typename']}")

    debut = time.time()
    try:
        feats = wfs.fetch(conf["url"], conf["typename"], bbox,
                          version=conf.get("version", "2.0.0"), page_size=50, max_features=50)
        # Une reponse 200 vide n'est pas un succes : sur une emprise habitee il
        # y a toujours un ecoulement. Zero entite signale un mauvais nom de
        # couche ou un ordre d'axes errone, pas une absence reelle.
        rapport.resultat(bool(feats), f"{len(feats)} troncons en {time.time() - debut:.1f} s",
                         "" if feats else "reponse vide : couche ou ordre d'axes suspect")
        if not feats:
            _lister_couches(rapport, conf["url"], conf.get("version", "2.0.0"), "hydro")
        if feats:
            props = feats[0].get("properties", {})
            rapport.ligne(f"  attributs disponibles : {', '.join(sorted(props)[:18])}")
            apercu = {k: props[k] for k in list(props)[:6]}
            rapport.ligne(f"  exemple : {apercu}")
            _natures_hydro(rapport, conf, bbox)
    except Exception as exc:
        rapport.resultat(False, type(exc).__name__, str(exc)[:220])
        _lister_couches(rapport, conf["url"], conf.get("version", "2.0.0"), "hydro")


def _natures_hydro(rapport: Rapport, conf: dict, bbox) -> None:
    """Natures et caractere fictif des troncons, avec leurs effectifs.

    C'est le depouillement qui manquait : un filtre trop large peut effacer
    une part entiere du reseau sans que rien ne l'annonce. Connaitre les
    valeurs reellement presentes permet de verifier ce qu'on ecarte.
    """
    from .sources import wfs

    try:
        feats = wfs.fetch(conf["url"], conf["typename"], bbox,
                          version=conf.get("version", "2.0.0"),
                          page_size=1000, max_features=2000)
    except Exception as exc:  # noqa: BLE001
        rapport.ligne(f"  (depouillement des natures impossible : {type(exc).__name__})")
        return

    natures: dict[str, int] = {}
    fictifs = 0
    for feat in feats:
        props = feat.get("properties") or {}
        cle = str(props.get("nature") or "(vide)")
        natures[cle] = natures.get(cle, 0) + 1
        if str(props.get("fictif", "")).lower() in ("true", "oui", "1"):
            fictifs += 1

    rapport.ligne(f"  natures rencontrees sur {len(feats)} troncons :")
    for nature, nombre in sorted(natures.items(), key=lambda t: -t[1]):
        rapport.ligne(f"     {nombre:>5}  {nature}")
    rapport.ligne(f"  troncons fictifs : {fictifs} "
                  "(conserves : ils assurent la continuite du reseau)")


def _altimetrie(rapport: Rapport, cfg, bbox) -> None:
    from .sources.elevation import ElevationClient

    conf = cfg.section("sources.elevation")
    rapport.titre("2. ALTIMETRIE (RGE ALTI / Geoplateforme)")
    rapport.ligne(f"  service         {conf['url']}")
    rapport.ligne(f"  ressource       {conf.get('resource')}")

    centre = ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
    points = [centre, (centre[0] + 0.002, centre[1]), (centre[0], centre[1] + 0.002)]
    debut = time.time()
    try:
        client = ElevationClient(cfg)
        # Un lot d'un seul point : cas que le service de profil rejetait par un
        # 400, alors qu'il survient des qu'un decoupage tombe juste.
        solo = client.elevations([centre])
        if solo and solo[0] is not None:
            rapport.resultat(True, "lot d'un seul point accepte", f"{solo[0]:.1f} m")
        else:
            rapport.resultat(False, "lot d'un seul point refuse",
                             "point d'entree inadapte aux requetes ponctuelles")
        zs = client.elevations(points)
        connues = [z for z in zs if z is not None]
        if connues:
            rapport.resultat(True, f"{len(connues)}/{len(points)} altitudes en {time.time() - debut:.1f} s",
                             ", ".join(f"{z:.1f} m" for z in connues))
        else:
            rapport.resultat(False, "aucune altitude retournee",
                             "hors couverture, ou format de reponse inattendu")
    except Exception as exc:
        rapport.resultat(False, type(exc).__name__, str(exc)[:220])


def _geologie(rapport: Rapport, cfg, bbox) -> None:
    from .sources import wfs

    conf = cfg.section("sources.geology")
    rapport.titre("3. GEOLOGIE (BRGM)")
    rapport.ligne(f"  service         {conf['url']}")

    for libelle, cle, motif in (
        ("formations", "formation_typenames", "FORMATION"),
        ("failles", "fault_typenames", "FAILLE"),
    ):
        rapport.ligne(f"  -- {libelle} --")
        couches = conf.get(cle, [])
        for nom in couches:
            rapport.ligne(f"     essai : {nom}")
        try:
            retenue, feats = wfs.fetch_first_available(
                conf["url"], couches, bbox, version=conf.get("version", "1.1.0"),
                page_size=50, max_features=50)
        except Exception as exc:
            rapport.resultat(False, f"{libelle} : {type(exc).__name__}", str(exc)[:200])
            continue

        if retenue:
            rapport.resultat(True, f"{libelle} : {len(feats)} entites", f"couche retenue {retenue}")
            if feats:
                props = feats[0].get("properties", {})
                rapport.ligne(f"     champs : {', '.join(sorted(props)[:16])}")
        else:
            rapport.resultat(False, f"{libelle} : aucune couche configuree ne repond")
            _lister_couches(rapport, conf["url"], conf.get("version", "1.1.0"), motif)


def _occurrences(rapport: Rapport, cfg, bbox) -> None:
    """Gites et anciennes mines : l'indice le plus direct de l'outil."""
    from .sources import gites

    conf = cfg.section("sources.occurrences")
    rapport.titre("4. GITES ET ANCIENNES MINES (BRGM)")
    if not conf.get("url"):
        rapport.ligne("  (non configure)")
        return
    rapport.ligne(f"  service         {conf['url']}")
    # Emprise elargie : ces objets sont rares, un carre de 2 km n'en contient
    # generalement aucun et donnerait un faux negatif.
    minx, miny, maxx, maxy = bbox
    marge = 0.2
    large = (minx - marge, miny - marge, maxx + marge, maxy + marge)
    rapport.ligne(f"  emprise elargie {','.join(f'{v:.3f}' for v in large)}")

    debut = time.time()
    try:
        couche = gites.fetch(cfg, large, "EPSG:2154")
    except Exception as exc:
        rapport.resultat(False, type(exc).__name__, str(exc)[:220])
        return

    if not len(couche):
        rapport.resultat(False, "aucune occurrence lue",
                         "couches absentes, ou GML non exploitable")
        return

    rapport.resultat(True, f"{len(couche)} occurrences en {time.time() - debut:.1f} s",
                     f"dont {couche.nb_aurifere} auriferes")
    for etiquette in couche.etiquettes[:6]:
        rapport.ligne(f"     {etiquette[:150]}")
    if couche.nb_aurifere == 0:
        rapport.ligne("  >>> aucune occurrence reconnue comme aurifere : verifier le champ")
        rapport.ligne("      de substance dans les exemples ci-dessus.")


def _lister_couches(rapport: Rapport, url: str, version: str, motif: str) -> None:
    """Sur echec, publie les noms de couches reellement disponibles."""
    from .sources import wfs

    rapport.ligne(f"     >>> couches publiees par le service contenant '{motif}' :")
    try:
        noms = wfs.capabilities(url, version=version, contains=motif, limit=40)
        if not noms:
            noms = wfs.capabilities(url, version=version, limit=40)
            rapport.ligne("     (aucune correspondance ; voici les 40 premieres couches)")
        for nom in noms:
            rapport.ligne(f"       - {nom}")
        if not noms:
            rapport.ligne("       (le service n'a publie aucun nom exploitable)")
    except Exception as exc:
        rapport.ligne(f"       GetCapabilities a echoue : {type(exc).__name__}: {str(exc)[:160]}")


def _analyse_reduite(rapport: Rapport, cfg, bbox) -> None:
    """Execute la chaine complete sur une petite emprise, pour aller au-dela
    de la simple joignabilite des services."""
    from . import pipeline

    rapport.titre("5. ANALYSE REELLE SUR PETITE EMPRISE")
    rapport.ligne(f"  emprise         {','.join(f'{v:.4f}' for v in bbox)}")
    debut = time.time()
    try:
        resultat = pipeline.run(cfg, bbox)
    except Exception as exc:
        rapport.resultat(False, f"{type(exc).__name__}", str(exc)[:220])
        rapport.ligne("  trace :")
        for ligne in traceback.format_exc().splitlines()[-12:]:
            rapport.ligne(f"    {ligne}")
        return

    segments = resultat["segments"]
    duree = time.time() - debut
    rapport.resultat(True, f"{len(segments)} troncons analyses en {duree:.1f} s")
    rapport.ligne(f"  formations geologiques : {resultat['n_formations']}")
    rapport.ligne(f"  accidents tectoniques  : {resultat['n_faults']}")

    if not segments:
        return
    meilleurs = sorted(segments, key=lambda s: -s.metrics.get("score", 0.0))[:5]
    couverture = sum(1 for s in segments if s.metrics.get("altitude_m") is not None) / len(segments)
    rapport.ligne(f"  couverture altimetrique : {couverture:.0%} des troncons")
    rapport.ligne("  meilleures cibles :")
    for rang, seg in enumerate(meilleurs, 1):
        m = seg.metrics
        nom = (seg.props.get("nom") or "sans nom")[:32]
        dominant = m["explication"][0]["libelle"] if m.get("explication") else "-"
        rapport.ligne(f"    {rang}. score {m['score']:.3f}  {nom:<32} {dominant} "
                      f"(confiance {m.get('confiance')})")

    actifs = {}
    for seg in segments:
        for cle, valeur in seg.metrics.get("scores", {}).items():
            if valeur:
                actifs[cle] = actifs.get(cle, 0) + 1
    rapport.ligne("  criteres effectivement declenches :")
    for cle, nombre in sorted(actifs.items(), key=lambda t: -t[1]):
        rapport.ligne(f"    {cle:<22} {nombre}/{len(segments)} troncons")
    manquants = [c for c in ("slope_break", "upstream_source", "placer_host", "confluence")
                 if c not in actifs]
    if manquants:
        rapport.ligne(f"  criteres jamais declenches : {', '.join(manquants)}")


def executer(cfg, bbox, chemin: str | Path, avec_analyse: bool = True) -> tuple[Path, int]:
    """Produit le rapport de diagnostic. Retourne (chemin, nombre d'echecs)."""
    rapport = Rapport()
    rapport.ligne("=" * LARGEUR)
    rapport.ligne("DIAGNOSTIC ORPAILLEUR".center(LARGEUR))
    rapport.ligne("=" * LARGEUR)

    collecteur = Collecteur()
    journal = logging.getLogger("orpailleur")
    journal.addHandler(collecteur)
    niveau = journal.level
    journal.setLevel(logging.INFO)
    try:
        _environnement(rapport, cfg)
        collecteur.drainer()
        for etape in (_hydrographie, _altimetrie, _geologie, _occurrences):
            etape(rapport, cfg, bbox)
            rapport.journal(collecteur.drainer())
        if avec_analyse:
            _analyse_reduite(rapport, cfg, bbox)
            rapport.journal(collecteur.drainer())
    finally:
        journal.removeHandler(collecteur)
        journal.setLevel(niveau)

    rapport.titre("SYNTHESE")
    rapport.ligne(f"  {rapport.echecs} echec(s) sur l'ensemble des verifications.")
    rapport.ligne("  Rapport a renvoyer tel quel.")

    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(rapport.texte(), encoding="utf-8")
    return chemin, rapport.echecs
