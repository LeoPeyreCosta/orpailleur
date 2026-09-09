"""Sonde exploratoire des services WFS.

Le diagnostic dit ce qui ne marche pas ; la sonde cherche ce qui marche. Elle
balaie une matrice de requetes -- noms de couches reellement publies, ordres
d'axes, versions de protocole -- et rapporte les combinaisons qui renvoient des
donnees, avec les attributs disponibles. C'est ce qui permet de corriger la
configuration sans deviner.
"""

from __future__ import annotations

import re
from pathlib import Path

import requests

from .sources.wfs import TIMEOUT, USER_AGENT

LARGEUR = 78

# Emprises de test : petite pour un reseau dense, large pour des objets rares
# comme les gites mineraux, qui seraient absents d'un carre de 2 km.
BBOX_SERREE = (1.190, 45.470, 1.215, 45.490)
BBOX_LARGE = (1.05, 45.35, 1.45, 45.65)


def _bbox_variantes(bbox):
    minx, miny, maxx, maxy = bbox
    return [
        ("lon,lat + EPSG:4326", f"{minx},{miny},{maxx},{maxy},EPSG:4326", "EPSG:4326"),
        ("lat,lon + EPSG:4326", f"{miny},{minx},{maxy},{maxx},EPSG:4326", "EPSG:4326"),
        ("lon,lat + CRS:84", f"{minx},{miny},{maxx},{maxy},CRS:84", "CRS:84"),
        ("lon,lat sans SRS", f"{minx},{miny},{maxx},{maxy}", None),
    ]


def _essai(url, typename, bbox_param, srs, version, sortie_json=True):
    """Une requete GetFeature. Retourne (nb_entites, apercu, message)."""
    type_cle = "typeNames" if version.startswith("2.") else "typeName"
    nb_cle = "count" if version.startswith("2.") else "maxFeatures"
    params = {
        "SERVICE": "WFS", "VERSION": version, "REQUEST": "GetFeature",
        type_cle: typename, "BBOX": bbox_param, nb_cle: "5",
    }
    if sortie_json:
        params["outputFormat"] = "application/json"
    if srs:
        params["srsName"] = srs

    try:
        r = requests.get(url, params=params, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as exc:
        return -1, {}, f"{type(exc).__name__}"

    if r.status_code != 200:
        court = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))[:110]
        return -1, {}, f"HTTP {r.status_code} {court}"

    try:
        data = r.json()
    except ValueError:
        if "<wfs:FeatureCollection" in r.text or "<gml:" in r.text:
            n = len(re.findall(r"<gml:featureMember|<wfs:member", r.text))
            return n, {}, "GML (pas de sortie JSON)"
        court = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text))[:110]
        return -1, {}, f"reponse non-JSON : {court}"

    feats = data.get("features", [])
    apercu = (feats[0].get("properties") or {}) if feats else {}
    return len(feats), apercu, ""


def _capacites(url, version="2.0.0"):
    """(type de service, liste des noms publies)."""
    try:
        r = requests.get(url, params={"SERVICE": "WFS", "VERSION": version,
                                      "REQUEST": "GetCapabilities"},
                         timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
    except requests.RequestException as exc:
        return f"injoignable ({type(exc).__name__})", []

    racine = re.search(r"<(?:\w+:)?(\w*Capabilities)\b", r.text)
    kind = racine.group(1) if racine else "inconnu"
    noms = []
    for m in re.finditer(r"<(?:\w+:)?Name>([^<]+)</(?:\w+:)?Name>", r.text):
        nom = m.group(1).strip()
        if nom and nom not in noms:
            noms.append(nom)
    return kind, noms


def _section(lignes, titre):
    lignes += ["", "=" * LARGEUR, titre, "=" * LARGEUR]


def _balayer(lignes, url, candidats, bbox, versions=("2.0.0", "1.1.0")):
    """Teste chaque couche sur toutes les variantes, s'arrete a la 1re reussite."""
    gagnants = []
    for typename in candidats:
        trouve = False
        for version in versions:
            for etiquette, bbox_param, srs in _bbox_variantes(bbox):
                n, apercu, message = _essai(url, typename, bbox_param, srs, version)
                if n > 0:
                    lignes.append(f"  [OK] {typename}")
                    lignes.append(f"       WFS {version} | {etiquette} | {n} entites")
                    if apercu:
                        champs = ", ".join(sorted(apercu)[:20])
                        lignes.append(f"       champs : {champs}")
                        extrait = {k: apercu[k] for k in list(apercu)[:8]}
                        lignes.append(f"       exemple : {str(extrait)[:300]}")
                    gagnants.append((typename, version, etiquette))
                    trouve = True
                    break
            if trouve:
                break
        if not trouve:
            n, _, message = _essai(url, typename, _bbox_variantes(bbox)[0][1], "EPSG:4326", versions[0])
            lignes.append(f"  [--] {typename}  ({message or 'aucune entite sur toutes les variantes'})")
    return gagnants


def executer(chemin: str | Path) -> Path:
    lignes = [ "=" * LARGEUR, "SONDE DES SERVICES".center(LARGEUR), "=" * LARGEUR ]

    # ---------------------------------------------------------- hydrographie
    url_ign = "https://data.geopf.fr/wfs/ows"
    _section(lignes, "A. HYDROGRAPHIE — Geoplateforme IGN")
    kind, noms = _capacites(url_ign)
    lignes.append(f"  service : {kind}, {len(noms)} couches publiees")
    interessants = [n for n in noms
                    if re.search(r"hydro|cours_d_eau|troncon|eau", n, re.I)][:25]
    lignes.append("  couches liees a l'eau :")
    for n in interessants:
        lignes.append(f"    - {n}")
    if not interessants and noms:
        lignes.append("    (aucune ; 25 premieres couches publiees :)")
        for n in noms[:25]:
            lignes.append(f"    - {n}")

    candidats = list(dict.fromkeys(
        ["BDTOPO_V3:troncon_hydrographique", "BDTOPO_V3:cours_d_eau"] + interessants))
    lignes.append("")
    lignes.append("  balayage (couche x version x ordre d'axes) :")
    _balayer(lignes, url_ign, candidats, BBOX_SERREE)

    # --------------------------------------------------------------- geologie
    url_brgm = "https://geoservices.brgm.fr/geologie"
    _section(lignes, "B. GEOLOGIE — BRGM")
    kind, noms = _capacites(url_brgm, "1.1.0")
    lignes.append(f"  service : {kind}, {len(noms)} couches publiees")

    prioritaires = ["GITES_PT", "GITES_EMP", "MINES_PT", "MINES_EMP",
                    "LITHO_1M_SIMPLIFIEE", "C50_L_DIVERS", "C50_P_STRUCT",
                    "C50_L_ISOVAL", "C50_P_DIVERS"]
    lignes.append("")
    lignes.append("  gites et mines (emprise large, ces objets sont rares) :")
    _balayer(lignes, url_brgm, ["GITES_PT", "GITES_EMP", "MINES_PT", "MINES_EMP"],
             BBOX_LARGE, versions=("1.1.0", "2.0.0"))
    lignes.append("")
    lignes.append("  lithologie et structures (emprise serree) :")
    _balayer(lignes, url_brgm,
             ["LITHO_1M_SIMPLIFIEE", "C50_L_DIVERS", "C50_P_STRUCT", "C50_L_ISOVAL", "C50_P_DIVERS"],
             BBOX_SERREE, versions=("1.1.0", "2.0.0"))

    autres = [n for n in noms if n not in prioritaires
              and re.search(r"geol|litho|struct|filon|C50|C250", n, re.I)][:30]
    if autres:
        lignes.append("")
        lignes.append("  autres couches geologiques publiees :")
        for n in autres:
            lignes.append(f"    - {n}")

    lignes += ["", "=" * LARGEUR, "Rapport a renvoyer tel quel.", ""]

    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin
