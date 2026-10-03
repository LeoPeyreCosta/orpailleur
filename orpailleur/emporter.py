"""Emporter une analyse sur le terrain : le fichier leger du telephone.

Une analyse complete pese plusieurs megaoctets -- une trentaine de proprietes
par troncon, les onze sous-scores, les gites a cote. Le telephone n'a besoin
que de ce qui sert debout dans la riviere : la geometrie, les faits mesurables
du troncon et ses sous-scores, pour en DEDUIRE ou poser la batee. Et il doit
le garder hors ligne, dans un stockage que les navigateurs plafonnent.

D'ou ce format reduit, « orpailleur-terrain/2 » :

  - une analyse, ou PLUSIEURS fusionnees : deux fenetres voisines se
    chevauchent toujours, et chacune decoupe la meme riviere avec son propre
    decalage. On dedoublonne par proximite des milieux de troncons, a nom egal ;
  - les criteres absents restent `null`, et non 0. La relecture passe par
    rejeu.preparer, qui les retrouve meme dans un export anterieur au correctif
    -- c'est le cas des fenetres du Gard calculees en septembre ;
  - les coordonnees sont arrondies a cinq decimales, soit le metre, dix fois
    mieux que le GPS d'un telephone.

Le fichier va dans front/terrain/zones/, que .gitignore ecarte : ce sont les
coins de prospection de l'utilisateur, et le site qui heberge l'application
est public.
"""

from __future__ import annotations

import datetime
import json
import logging
import math
import re
import unicodedata
from pathlib import Path
from typing import Any

from . import rejeu, version_du_code
from .scoring.model import CRITERIA

log = logging.getLogger(__name__)

FORMAT = "orpailleur-terrain/2"
DOSSIER_PAR_DEFAUT = Path(__file__).resolve().parent.parent / "front" / "terrain" / "zones"

# Deux troncons de meme nom dont les milieux sont a moins de cette distance sont
# tenus pour le meme. Deux fenetres voisines decoupent la meme riviere avec un
# decalage quelconque, donc des milieux a moins de 100 m ; deux troncons
# reellement consecutifs de 200 m ont leurs milieux a 200 m. Le seuil tombe
# entre les deux.
DOUBLON_M = 120.0


def _slug(nom: str) -> str:
    """« Gardons d'Anduze » -> « gardons-d-anduze », pour un nom de fichier."""
    sans_accent = "".join(c for c in unicodedata.normalize("NFD", nom)
                          if unicodedata.category(c) != "Mn")
    propre = re.sub(r"[^a-z0-9]+", "-", sans_accent.lower()).strip("-")
    return propre or "zone"


def _lignes(geometry: dict | None) -> list:
    if not geometry:
        return []
    if geometry.get("type") == "LineString":
        return [geometry["coordinates"]]
    if geometry.get("type") == "MultiLineString":
        return list(geometry["coordinates"])
    return []


def _arrondir(coords) -> list[list[float]]:
    return [[round(float(c[0]), 5), round(float(c[1]), 5)] for c in coords]


def _troncon(identifiant: int, props: dict[str, Any], scores: dict[str, float | None],
             pts) -> dict[str, Any]:
    """Ce que le terrain lit d'un troncon. Les cles sont courtes mais lisibles :
    le fichier doit rester ouvrable a la main.

    L'identifiant est renumerote : chaque analyse numerote ses troncons a partir
    de zero, et deux fenetres fusionnees auraient donc des doublons d'identifiant.
    Un releve cite l'identifiant DU FICHIER EMPORTE, qu'il faut donc conserver
    avec les releves.
    """
    return {
        "id": identifiant,
        "nom": props.get("nom"),
        "score": props.get("score"),
        "piegeage": props.get("piegeage"),
        "disponibilite": props.get("disponibilite"),
        "intrados": props.get("intrados"),
        "largeur": props.get("largeur_estimee_m"),
        "largeur_vallee": props.get("largeur_vallee_m"),
        "pente": props.get("pente_locale"),
        "pente_amont": props.get("pente_amont"),
        "sinuosite": props.get("sinuosite"),
        "rayon": props.get("rayon_courbure_m"),
        "altitude": props.get("altitude_m"),
        "nature": props.get("nature_du_lit"),
        "stagnant": bool(props.get("lit_stagnant")),
        "acces": props.get("acces_m"),
        "acces_voie": props.get("acces_voie"),
        "confluence_m": props.get("confluence_m"),    # absent des analyses anterieures
        "indice_amont": props.get("indice_amont"),
        "indice_detail": props.get("indice_amont_detail"),
        "indice_km": props.get("indice_amont_km"),
        "arsenic_station": props.get("anomalie_station"),
        "arsenic_km": props.get("anomalie_km"),
        "s": {c: scores.get(c) for c in CRITERIA},
        "pts": pts,
    }


class _Dedoublonneur:
    """Grille de hachage sur les milieux de troncons : on ne compare qu'aux
    voisins de cellule, jamais a tout le lot."""

    def __init__(self, pas_m: float = DOUBLON_M):
        self.pas = pas_m
        self.cellules: dict[tuple[int, int], list[tuple[str | None, float, float]]] = {}
        self.mx: float | None = None      # metres par degre de longitude, fixe au 1er point

    def _metres(self, lon: float, lat: float) -> tuple[float, float]:
        if self.mx is None:
            self.mx = math.cos(math.radians(lat)) * 111320.0
        return lon * self.mx, lat * 110540.0

    def est_doublon(self, nom: str | None, lon: float, lat: float) -> bool:
        x, y = self._metres(lon, lat)
        cx, cy = math.floor(x / self.pas), math.floor(y / self.pas)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for autre_nom, px, py in self.cellules.get((cx + dx, cy + dy), ()):
                    if autre_nom == nom and math.hypot(px - x, py - y) < self.pas:
                        return True
        self.cellules.setdefault((cx, cy), []).append((nom, x, y))
        return False


def _union(emprises: list[list[float]]) -> list[float] | None:
    if not emprises:
        return None
    return [min(e[0] for e in emprises), min(e[1] for e in emprises),
            max(e[2] for e in emprises), max(e[3] for e in emprises)]


def _mettre_a_jour_index(dossier: Path, entree: dict[str, Any]) -> Path:
    """La liste des zones emportees, que l'application peut proposer si elle
    est hebergee avec elles. Une entree de meme fichier est remplacee."""
    chemin = dossier / "index.json"
    liste: list[dict[str, Any]] = []
    if chemin.exists():
        try:
            liste = json.loads(chemin.read_text(encoding="utf-8"))
            if not isinstance(liste, list):
                liste = []
        except (OSError, ValueError):
            liste = []
    liste = [z for z in liste if z.get("fichier") != entree["fichier"]]
    liste.insert(0, entree)
    chemin.write_text(json.dumps(liste, ensure_ascii=False, indent=1), encoding="utf-8")
    return chemin


def emporter(entrees, nom: str, sortie: str | Path | None = None,
             dossier: str | Path | None = None) -> dict[str, Any]:
    """Fusionne des analyses en un fichier leger pour le telephone."""
    if not entrees:
        raise ValueError("au moins une analyse est necessaire (--entree).")
    dossier = Path(dossier) if dossier else DOSSIER_PAR_DEFAUT
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = Path(sortie) if sortie else dossier / f"{_slug(nom)}.json"

    troncons: list[dict[str, Any]] = []
    emprises, codes, seuils = [], [], []
    doublons = irreproductibles = 0
    octets_entree = 0
    dedoublonneur = _Dedoublonneur()

    for brut in entrees:
        entree = Path(brut)
        octets_entree += entree.stat().st_size
        donnees = json.loads(entree.read_text(encoding="utf-8"))
        prep = rejeu.preparer(donnees)
        irreproductibles += prep["irreproductibles"]
        if prep.get("code"):
            codes.append(prep["code"])
        if prep.get("seuil") is not None:
            seuils.append(prep["seuil"])
        meta = donnees.get("metadata") or {}
        if meta.get("emprise"):
            emprises.append(list(meta["emprise"]))

        for feat, props, scores in prep["troncons"]:
            for ligne in _lignes(feat.get("geometry")):
                if len(ligne) < 2:
                    continue
                pts = _arrondir(ligne)
                milieu = pts[len(pts) // 2]
                if dedoublonneur.est_doublon(props.get("nom"), milieu[0], milieu[1]):
                    doublons += 1
                    continue
                troncons.append(_troncon(len(troncons), props, scores, pts))

    if not troncons:
        raise ValueError("aucun troncon exploitable dans les analyses fournies.")

    zone = {
        "format": FORMAT,
        "nom": nom,
        # Le code qui a PRODUIT l'analyse -- celui dont dependent les scores --
        # et, a part, celui qui a fabrique ce fichier. Un releve note sur le
        # terrain doit pouvoir dire lequel des deux l'a guide.
        "code": "+".join(dict.fromkeys(codes)) if codes else None,
        "emporte_par": version_du_code(),
        "genere": datetime.datetime.now().isoformat(timespec="minutes"),
        "seuil": seuils[0] if seuils else None,
        "emprise": _union(emprises),
        "sources": [Path(e).name for e in entrees],
        "troncons": troncons,
    }
    texte = json.dumps(zone, ensure_ascii=False, separators=(",", ":"))
    chemin.write_text(texte, encoding="utf-8")

    # L'index ne recense que les zones rangees dans le dossier de l'application :
    # un fichier ecrit ailleurs (--sortie) n'a pas vocation a y etre propose.
    index = None
    if chemin.resolve().parent == dossier.resolve():
        index = _mettre_a_jour_index(dossier, {
            "fichier": chemin.name, "nom": nom, "genere": zone["genere"],
            "code": zone["code"], "troncons": len(troncons), "emprise": zone["emprise"],
        })

    return {
        "chemin": chemin, "index": index, "troncons": len(troncons),
        "cours_d_eau": len({t["nom"] for t in troncons}),
        "doublons": doublons, "irreproductibles": irreproductibles,
        "octets_entree": octets_entree, "octets_sortie": len(texte.encode("utf-8")),
    }


def resumer(bilan: dict[str, Any]) -> str:
    """Compte rendu en clair, pour la ligne de commande."""
    mo = lambda n: f"{n / 1e6:.2f} Mo" if n >= 1e5 else f"{n / 1e3:.0f} ko"
    lignes = [
        f"  {bilan['troncons']} troncons sur {bilan['cours_d_eau']} cours d'eau",
        f"  {mo(bilan['octets_entree'])} en entree -> {mo(bilan['octets_sortie'])} emportes",
        f"  fichier : {bilan['chemin']}",
    ]
    if bilan["doublons"]:
        lignes.append(f"  {bilan['doublons']} troncon(s) en double entre les fenetres, fusionnes")
    if bilan["irreproductibles"]:
        lignes.append(f"  {bilan['irreproductibles']} troncon(s) irreproductibles ecartes "
                      "(voir rejeu.py)")
    if bilan["octets_sortie"] > 10_000_000:
        lignes.append("  ATTENTION : au-dela de 10 Mo, le chargement sur telephone devient")
        lignes.append("  long et le stockage hors ligne incertain. Emportez moins de fenetres.")
    return "\n".join(lignes)
