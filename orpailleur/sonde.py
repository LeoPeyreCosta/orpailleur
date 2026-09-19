"""Sonde exploratoire des services WFS.

Le diagnostic dit ce qui ne marche pas ; la sonde cherche ce qui marche. Elle
balaie une matrice de requetes -- noms de couches reellement publies, ordres
d'axes, versions de protocole -- et rapporte les combinaisons qui renvoient des
donnees, avec les attributs disponibles. C'est ce qui permet de corriger la
configuration sans deviner.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import requests

from . import version_du_code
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


def _rapporter(lignes, typename, version, etiquette, n, apercu):
    """Compte rendu d'une couche qui repond, avec ses attributs."""
    lignes.append(f"  [OK] {typename}")
    lignes.append(f"       WFS {version} | {etiquette} | {n} entites")
    if apercu:
        lignes.append(f"       champs : {', '.join(sorted(apercu)[:22])}")
        extrait = {k: apercu[k] for k in list(apercu)[:8]}
        lignes.append(f"       exemple : {str(extrait)[:320]}")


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


# Familles de mots-cles servant a trier un catalogue de plusieurs centaines de
# couches. Le but n'est pas d'etre exhaustif mais de ne rien rater d'utile.
FAMILLES = {
    "hydrographie": r"hydro|cours_d_eau|troncon|riviere|plan_d_eau|surface_hydro",
    "geologie": r"geol|litho|struct|faille|filon|C50|C250|GITE|MINE|BSS",
    "geochimie": r"geochim|sediment|inventaire|echantillon|analyse|element",
    "acces": r"route|chemin|sentier|voie|piste",
    "sol et couvert": r"ocs|occupation|foret|vegetation|corine|clc",
    "altimetrie": r"alti|mnt|mns|lidar|elevation|rgealti",
    "administratif": r"commune|departement|limite|parcelle|cadastre",
}


def _catalogue(lignes, libelle, url, version="2.0.0", par_famille=14):
    """Inventaire des couches publiees, triees par famille de mots-cles.

    Un service peut exposer des centaines de couches ; les parcourir a l'oeil
    est irrealiste et se limiter a celles qu'on connait deja garantit de ne
    rien decouvrir. On les trie donc, et l'on garde les premieres de chaque
    famille utile.
    """
    lignes.append(f"  {libelle} — {url}")
    kind, noms = _capacites(url, version)
    lignes.append(f"    service : {kind}, {len(noms)} couche(s) publiee(s)")
    if not noms:
        return []

    classees = set()
    for famille, motif in FAMILLES.items():
        trouves = [n for n in noms if re.search(motif, n, re.I)]
        classees.update(trouves)
        if not trouves:
            continue
        lignes.append(f"    -- {famille} ({len(trouves)}) --")
        for nom in trouves[:par_famille]:
            lignes.append(f"       {nom}")
        if len(trouves) > par_famille:
            lignes.append(f"       ... {len(trouves) - par_famille} autres")

    reste = [n for n in noms if n not in classees]
    if reste:
        lignes.append(f"    -- hors familles : {len(reste)} couche(s), 12 premieres --")
        for nom in reste[:12]:
            lignes.append(f"       {nom}")
    return noms


def _capacites_wmts(lignes, url):
    """Couches WMTS reellement publiees.

    La carte reference cinq fonds historiques par des noms codes en dur, jamais
    verifies : une couche renommee se traduirait par des tuiles vides, sans
    aucun message d'erreur.
    """
    attendus = [
        "GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2",
        "ORTHOIMAGERY.ORTHOPHOTOS",
        "ORTHOIMAGERY.ORTHOPHOTOS.1950-1965",
        "GEOGRAPHICALGRIDSYSTEMS.MAPS.SCAN50.1950",
        "GEOGRAPHICALGRIDSYSTEMS.ETATMAJOR10",
        "GEOGRAPHICALGRIDSYSTEMS.ETATMAJOR40",
    ]
    try:
        r = requests.get(url, params={"SERVICE": "WMTS", "REQUEST": "GetCapabilities"},
                         timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
    except requests.RequestException as exc:
        lignes.append(f"    [--] GetCapabilities WMTS : {type(exc).__name__}")
        return

    # Decoupage en blocs <Layer> : un identifiant valide ne suffit pas, encore
    # faut-il demander le bon style, le bon format et la bonne matrice de
    # tuiles. Une seule de ces trois valeurs fausse rend la couche invisible,
    # sans message d'erreur -- exactement le defaut constate sur la carte.
    blocs = re.findall(r"<Layer>(.*?)</Layer>", r.text, re.S)
    couches = {}
    for bloc in blocs:
        ident = re.search(r"<(?:\w+:)?Identifier>([^<]+)</(?:\w+:)?Identifier>", bloc)
        if not ident:
            continue
        nom = ident.group(1).strip()
        styles = re.findall(r"<Style[^>]*>.*?<(?:\w+:)?Identifier>([^<]+)</", bloc, re.S)
        formats = re.findall(r"<Format>([^<]+)</Format>", bloc)
        matrices = re.findall(r"<TileMatrixSet>([^<]+)</TileMatrixSet>", bloc)
        niveaux = re.findall(r"<TileMatrix>([^<]+)</TileMatrix>", bloc)
        couches[nom] = {
            "styles": styles, "formats": formats, "matrices": matrices,
            "zooms": (niveaux[0], niveaux[-1]) if niveaux else None,
            # Une <Dimension> TIME rendrait le millesime choisissable tuile par
            # tuile ; c'est la seule facon propre d'afficher l'annee d'une
            # orthophoto, et rien ne dit que l'IGN la publie.
            "dimensions": re.findall(
                r"<Dimension>.*?<(?:\w+:)?Identifier>([^<]+)</", bloc, re.S),
        }

    noms = sorted(couches)
    lignes.append(f"    {len(noms)} couche(s) decrite(s)")
    lignes.append("    -- fonds utilises par la carte, avec leurs parametres reels --")
    for attendu in attendus:
        detail = couches.get(attendu)
        if not detail:
            lignes.append(f"       [ABSENT] {attendu}")
            continue
        lignes.append(f"       [OK] {attendu}")
        lignes.append(f"            style   : {', '.join(detail['styles']) or '(aucun)'}")
        lignes.append(f"            format  : {', '.join(detail['formats']) or '(aucun)'}")
        lignes.append(f"            matrice : {', '.join(detail['matrices']) or '(aucune)'}")
        if detail["zooms"]:
            lignes.append(f"            zooms   : {detail['zooms'][0]} a {detail['zooms'][1]}")
    # Le millesime des orthophotos. « Photo aerienne actuelle » est une
    # mosaique de campagnes departementales : l'annee varie d'un endroit a
    # l'autre de la meme couche. Deux mecanismes pourraient la donner, et l'on
    # regarde si l'un des deux existe reellement plutot que de le supposer.
    lignes.append("    -- millesime des orthophotos : mecanisme disponible ? --")
    ortho = couches.get("ORTHOIMAGERY.ORTHOPHOTOS")
    if ortho is None:
        lignes.append("       [--] ORTHOIMAGERY.ORTHOPHOTOS absente : rien a dire")
    elif ortho["dimensions"]:
        lignes.append("       [OK] dimension(s) declaree(s) : "
                      + ", ".join(ortho["dimensions"]))
        lignes.append("            le millesime est donc choisissable, et affichable.")
    else:
        lignes.append("       [non] aucune <Dimension> : le millesime n'est pas")
        lignes.append("             choisissable sur cette couche.")
    dates = [n for n in noms
             if re.search(r"DATE|MILLESIME|GRAPHE|PVA|PRISEDEVUE|EMPRISE", n, re.I)]
    if dates:
        lignes.append("       couche(s) au nom evoquant des dates, a examiner :")
        for nom in dates[:15]:
            lignes.append(f"            {nom}")
    else:
        lignes.append("       aucune couche dont le nom evoque une date de prise de vue.")
        lignes.append("       -> la carte se rabat sur la periode declaree du fond et")
        lignes.append("          renvoie au tableau PDF officiel, par departement.")

    anciens = [n for n in noms if re.search(r"1950|ETATMAJOR|HISTO|ANCIEN|SCAN50", n, re.I)]
    if anciens:
        lignes.append("    -- couches historiques disponibles, avec leurs parametres --")
        for nom in anciens[:20]:
            d = couches[nom]
            lignes.append(f"       {nom}")
            lignes.append(f"            {', '.join(d['styles']) or '-'} | "
                          f"{', '.join(d['formats']) or '-'} | "
                          f"{', '.join(d['matrices']) or '-'}"
                          + (f" | zooms {d['zooms'][0]}-{d['zooms'][1]}" if d["zooms"] else ""))


def _section(lignes, titre):
    lignes += ["", "=" * LARGEUR, titre, "=" * LARGEUR]


def _balayer(lignes, url, candidats, bbox, versions=("2.0.0", "1.1.0"), connu=None):
    """Teste chaque couche jusqu'a la premiere reussite.

    `connu` donne la combinaison (version, variante d'axes) deja identifiee sur
    ce service : l'essayer d'abord evite de rejouer des dizaines de requetes
    inutiles a chaque couche. Le balayage complet reste le filet de securite.
    """
    gagnants = []
    for typename in candidats:
        trouve = False

        if connu:
            version, indice = connu
            etiquette, bbox_param, srs = _bbox_variantes(bbox)[indice]
            n, apercu, message = _essai(url, typename, bbox_param, srs, version)
            if n <= 0:
                n, apercu, message = _essai(url, typename, bbox_param, srs, version, sortie_json=False)
            if n > 0:
                _rapporter(lignes, typename, version, etiquette, n, apercu)
                gagnants.append((typename, version, etiquette))
                continue

        for version in versions:
            for etiquette, bbox_param, srs in _bbox_variantes(bbox):
                n, apercu, message = _essai(url, typename, bbox_param, srs, version)
                if n <= 0:
                    n, apercu, message = _essai(url, typename, bbox_param, srs, version, sortie_json=False)
                if n > 0:
                    _rapporter(lignes, typename, version, etiquette, n, apercu)
                    gagnants.append((typename, version, etiquette))
                    trouve = True
                    break
            if trouve:
                break
        if not trouve:
            n, _, message = _essai(url, typename, _bbox_variantes(bbox)[0][1], "EPSG:4326", versions[0])
            lignes.append(f"  [--] {typename}  ({message or 'aucune entite sur toutes les variantes'})")
    return gagnants


# ---------------------------------------------------------------------------
# Inventaire des pistes. Tout est declaratif : ajouter une hypothese consiste a
# ajouter une ligne, sans toucher a la mecanique.
# ---------------------------------------------------------------------------

# Combinaisons deja identifiees comme fonctionnelles : (version, indice de
# variante d'axes dans _bbox_variantes). Les essayer en premier evite de
# rejouer des dizaines de requetes par couche.
CONNU_IGN = ("2.0.0", 0)     # WFS 2.0, lon,lat + EPSG:4326, sortie JSON
CONNU_BRGM = ("1.0.0", 0)    # WFS 1.0, lon,lat + EPSG:4326, sortie GML

# Points d'entree BRGM a decouvrir. Un seul est documente ; les autres sont des
# hypotheses sur la diffusion de la geochimie de l'Inventaire minier.
ENDPOINTS_BRGM = [
    ("geologie (connu)", "https://geoservices.brgm.fr/geologie"),
    ("odmgm", "https://geoservices.brgm.fr/odmgm"),
    ("geochimie", "https://geoservices.brgm.fr/geochimie"),
    ("mineral", "https://geoservices.brgm.fr/mineral"),
    ("risques", "https://geoservices.brgm.fr/risques"),
    ("inventaire", "https://geoservices.brgm.fr/inventaire"),
    ("mapsref infoterre", "https://mapsref.brgm.fr/wxs/infoterre/geolfrance"),

    # Anciens travaux miniers. BDCavites recense explicitement les cavites
    # *hors mines* ; les travaux miniers eux-memes relevent de Georisques, qui
    # cartographie puits, galeries et emprises d'anciennes exploitations. Un
    # secteur deja travaille par les anciens est la confirmation la plus
    # directe qu'il y avait quelque chose a y prendre.
    ("georisques", "https://www.georisques.gouv.fr/services"),
    ("mapsref bdrisques", "http://mapsref.brgm.fr/wxs/risques/bdrisques"),

    # Sandre : diffuseur de la BD TOPAGE, referentiel hydrographique national
    # qui porte lui aussi les bassins versants topographiques. Voie de repli si
    # la couche Geoplateforme ne convient pas.
    ("sandre", "https://services.sandre.eaufrance.fr/geo/sandre"),
]

# Couches Geoplateforme utiles au modele mais non encore exploitees.
PISTES_IGN = [
    ("BDTOPO_V3:surface_hydrographique",
     "polygone de la surface en eau : largeur reelle du lit, au lieu d'une classe"),
    ("BDTOPO_V3:troncon_de_route",
     "accessibilite : distance de chaque cible a l'acces le plus proche"),
    ("BDTOPO_V3:plan_d_eau",
     "retenues et etangs, ou l'or s'enfouit sous les fines"),
    ("BDTOPO_V3:noeud_hydrographique",
     "confluences declarees, controle de mon nodage geometrique"),
    ("BDCARTO_V5:troncon_hydrographique",
     "porte parfois l'ordre de Strahler, substitut de surface de bassin"),
    ("BDTOPO_V3:zone_d_habitation",
     "proximite du bati, indicateur d'acces et de gene"),

    # Le bassin versant reel, au lieu de la loi de Hack et du demi-disque.
    # Deux approximations grossieres du modele reposent sur son absence : la
    # surface drainee, aujourd'hui deduite de la longueur du chevelu cumule, et
    # l'amont regional, devine dans un demi-disque ouvert vers l'amont. Un
    # polygone de bassin versant remplace les deux par la geometrie exacte, et
    # sur le meme service, au meme format que le reste.
    ("BDTOPO_V3:bassin_versant_topographique",
     "LE bassin versant reel. Quels champs porte-t-il -- surface, code "
     "hydrographique, lien vers le cours d'eau principal ? repond-il sur une "
     "emprise de travail ?"),
]

# Couches BRGM candidates pour la geochimie et les indices.
# Couches reperees dans les catalogues des autres points d'entree BRGM.
PISTES_BRGM_AUTRES = [
    ("https://geoservices.brgm.fr/odmgm", "EXPLOIT_FERMEE_P",
     "exploitations fermees : contiennent-elles d'anciennes sabliers alluvionnaires ?"),
    ("https://geoservices.brgm.fr/odmgm", "EXPLOIT_FERMEE_L",
     "idem, objets lineaires"),
    ("https://geoservices.brgm.fr/odmgm", "ROCHE_MEUBLE_HORS_ENJEUX",
     "roches meubles : gisements alluvionnaires exploitables"),
    ("https://geoservices.brgm.fr/risques", "NEOPAL_FAILLE",
     "failles neotectoniques. Quaternaires, donc SANS rapport avec les filons "
     "hercyniens qui portent l'or : sondee pour memoire, pas pour usage"),

    # BD Charm-50 : la carte geologique harmonisee au 1/50 000, vectorisee.
    # Le modele lit aujourd'hui LITHO_1M_SIMPLIFIEE, au millionieme -- douze
    # polygones sur l'emprise du Salat la ou le 1/50 000 en donnerait des
    # centaines. C'est la donnee qui decide de la classe lithologique, donc de
    # la disponibilite, donc de tout le classement. Le point d'entree odmgm
    # est annonce comme service de telechargement INSPIRE : il sert peut-etre
    # ces couches, que le point d'entree "geologie" ne publie pas.
    ("https://geoservices.brgm.fr/odmgm", "GEO050K_HARM_FGEOL",
     "formations geologiques du 1/50 000 harmonise : hypothese de nom"),
    ("https://geoservices.brgm.fr/odmgm", "GEO050K_HARM_S_FGEOL",
     "idem, convention de nommage des livraisons departementales"),
    ("https://geoservices.brgm.fr/odmgm", "CHARM50_FGEOL",
     "idem, sous le nom court de la base"),
    ("https://geoservices.brgm.fr/geologie", "GEO050K_HARM_FGEOL",
     "et sur le point d'entree deja utilise, au cas ou"),
]

PISTES_BRGM = [
    ("GITES_PT", "gites mineraux, deja exploite"),
    ("GEOCHIMIE", "hypothese de nom pour la geochimie de l'Inventaire"),
    ("GEOCHIMIE_SEDIMENT", "idem"),
    ("SEDIMENT_RUISSEAU", "idem"),
    ("INVENTAIRE_MINIER", "idem"),
    ("ECHANTILLON", "idem"),
    ("C50_P_STRUCT", "objets structuraux ponctuels du 1/50 000"),
    ("SCAN_F_GEOL50_CATALOG", "emprises des cartes geologiques au 1/50 000"),
]

# API REST. `chemin_donnees` dit ou lire le nombre d'enregistrements.
PISTES_REST = [
    ("Hub'Eau — stations hydrometriques",
     "https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations",
     {"bbox": "1.05,45.35,1.45,45.65", "size": "5", "format": "json"},
     "debits mesures, pour calibrer l'estimation du bassin par la loi de Hack"),
    ("Hub'Eau — debits mensuels moyens",
     "https://hubeau.eaufrance.fr/api/v1/hydrometrie/obs_elab",
     {"code_entite": "Y2102010", "grandeur_hydro_elab": "QmM", "size": "3"},
     "module d'une station"),
    ("Hub'Eau — debits instantanes maximaux (crue)",
     "https://hubeau.eaufrance.fr/api/v1/hydrometrie/obs_elab",
     {"code_entite": "Y2102010", "grandeur_hydro_elab": "QIXM", "size": "3"},
     "l'or ne transite que lorsqu'une crue disloque le pavage : c'est CE debit "
     "qui gouverne le transport, non le module"),
    ("Hub'Eau — qualite des cours d'eau (analyses)",
     "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/analyse_pc",
     {"code_departement": "87", "libelle_parametre": "Arsenic", "size": "3"},
     "l'arsenic est le traceur classique des mineralisations aurifers"),
    ("Geoplateforme — altimetrie, ressource courante",
     "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json",
     {"lon": "1.203", "lat": "45.512", "resource": "ign_rge_alti_wld", "zonly": "true"},
     "reference : ce que l'outil utilise aujourd'hui"),
    ("Geoplateforme — altimetrie LiDAR HD",
     "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json",
     {"lon": "1.203", "lat": "45.512", "resource": "ign_lidar_hd_mnt", "zonly": "true"},
     "hypothese de nom : le LiDAR HD a 50 cm affinerait les sections en travers"),
    ("Geoplateforme — altimetrie, ressources publiees",
     "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/resources.json",
     {},
     "liste des ressources ; 405 au dernier essai, autre chemin tente ci-dessous"),
    ("Geoplateforme — altimetrie, catalogue des ressources",
     "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/resources",
     {},
     "meme objectif, sans extension de format"),
    ("Hub'Eau — debits elabores (chemin v2)",
     "https://hubeau.eaufrance.fr/api/v2/hydrometrie/obs_elab",
     {"code_entite": "Y2102010", "grandeur_hydro_elab": "QmM", "size": "3"},
     "le chemin v1 renvoyait 403 : la version a peut-etre change"),
    ("Hub'Eau — arsenic, stations du Limousin",
     "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/station_pc",
     {"code_departement": "87,19,23", "size": "5"},
     "2577 analyses d'arsenic recensees en Haute-Vienne au dernier passage : "
     "ou sont-elles, et le geocodage permet-il de les rattacher au reseau ?"),

    # -- Geochimie des sediments ------------------------------------------
    # Le point de blocage du modele. L'inventaire BRGM recense des *gisements*,
    # c'est-a-dire ce que l'industrie a juge exploitable : un district minier y
    # figure exhaustivement, une riviere orpaillee par les Romains pas du tout.
    # La disponibilite en herite, et c'est elle qui porte toute la
    # discrimination du modele. Une teneur *mesuree* dans le sediment du lit
    # serait la premiere donnee non circulaire : elle ne dit pas ce qu'on a
    # cherche, elle dit ce qu'il y a. L'arsenic est le traceur classique de
    # l'or dans le socle francais -- l'arsenopyrite accompagne les filons --
    # et il est analyse en routine, ce que l'or n'est pas.
    ("Hub'Eau — stations de qualite, emprise du Salat",
     "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/station_pc",
     {"bbox": "1.00,42.90,1.30,43.10", "size": "5"},
     "le filtre bbox fonctionne-t-il ? sans lui, rien n'est rattachable a une "
     "emprise de travail"),
    ("Hub'Eau — analyses par emprise, Salat",
     "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/analyse_pc",
     {"bbox": "1.00,42.90,1.30,43.10", "libelle_parametre": "Arsenic", "size": "3"},
     "meme question sur les analyses elles-memes, la ou sont les teneurs"),
    ("Hub'Eau — analyses, quels supports",
     "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/analyse_pc",
     {"code_departement": "87", "libelle_parametre": "Arsenic", "size": "3",
      "fields": "code_support,libelle_support,resultat,symbole_unite,"
                "libelle_station,longitude,latitude,date_prelevement"},
     "eau ou sediment ? seul le sediment porte la signature d'un placer ; "
     "l'arsenic dissous ne dit presque rien"),
    ("Hub'Eau — analyses sur sediment (support 6)",
     "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/analyse_pc",
     {"code_departement": "87", "code_support": "6", "size": "3"},
     "6 est le code SANDRE du sediment : la couche existe-t-elle ici ?"),
    ("Hub'Eau — l'or est-il analyse ?",
     "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/analyse_pc",
     {"code_departement": "87,19,23,09,30", "libelle_parametre": "Or", "size": "3"},
     "peu probable, mais une reponse non vide dispenserait de tout traceur"),
    ("Sandre — parametres nommes « or »",
     "https://api.sandre.eaufrance.fr/referentiels/v1/par.json",
     {"filter": '{"LbLongParametre":{"$like":"%or%"}}', "outputSchema": "SANDREv4",
      "size": "5"},
     "nomenclature officielle : sous quel libelle exact chercher l'or et "
     "l'arsenic"),
]

# Services de tuiles a verifier.
WMTS_IGN = "https://data.geopf.fr/wmts"

def _sonder_rest(lignes, libelle, url, params, usage):
    lignes.append(f"  {libelle}")
    lignes.append(f"    {usage}")
    try:
        r = requests.get(url, params=params, timeout=TIMEOUT,
                         headers={"User-Agent": USER_AGENT})
    except requests.RequestException as exc:
        lignes.append(f"    [--] {type(exc).__name__}")
        return
    # 206 Partial Content : Hub'Eau l'emploie des que le resultat est pagine.
    # C'est un succes, et le compter comme un echec masquait des jeux entiers.
    if r.status_code not in (200, 206):
        message = re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", r.text)).strip()
        lignes.append(f"    [--] HTTP {r.status_code} : {message[:130]}")
        return
    try:
        data = r.json()
    except ValueError:
        lignes.append(f"    [--] reponse non-JSON : {r.text[:120]}")
        return

    if isinstance(data, dict):
        entrees = (data.get("data") or data.get("features")
                   or data.get("elevations") or data.get("resources") or [])
        nombre = data.get("count", len(entrees))
        lignes.append(f"    [OK] HTTP {r.status_code} — {nombre} enregistrement(s)")
        premier = entrees[0] if entrees else None
        if isinstance(premier, dict):
            champs = sorted(premier.get("properties", premier))
            lignes.append(f"    champs : {', '.join(champs[:20])}")
            extrait = {k: premier.get(k) for k in list(champs)[:6]}
            lignes.append(f"    exemple : {str(extrait)[:250]}")
        elif premier is not None:
            lignes.append(f"    exemple : {str(premier)[:150]}")
    else:
        lignes.append(f"    [OK] HTTP {r.status_code} — {str(data)[:150]}")


def _getfeatureinfo(lignes, url, couche, bbox):
    """Interroge le WMS en un point, pour lire des libelles plutot que des codes.

    Le WFS livre la nomenclature des gites en codes numeriques dont les tables
    de correspondance ne sont pas publiees. Un serveur WMS applique en revanche
    ses propres modeles de mise en forme : GetFeatureInfo renvoie parfois la
    version decodee de ces memes champs. C'est le seul angle restant sans
    documentation.
    """
    minx, miny, maxx, maxy = bbox
    for format_info in ("text/html", "text/plain", "application/vnd.ogc.gml", "application/json"):
        params = {
            "SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetFeatureInfo",
            "LAYERS": couche, "QUERY_LAYERS": couche,
            "SRS": "EPSG:4326", "BBOX": f"{minx},{miny},{maxx},{maxy}",
            "WIDTH": "512", "HEIGHT": "512", "X": "256", "Y": "256",
            "INFO_FORMAT": format_info, "FEATURE_COUNT": "5",
        }
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT,
                             headers={"User-Agent": USER_AGENT})
        except requests.RequestException as exc:
            lignes.append(f"    [--] {format_info} : {type(exc).__name__}")
            continue
        if r.status_code != 200 or not r.text.strip():
            lignes.append(f"    [--] {format_info} : HTTP {r.status_code}")
            continue

        texte = re.sub(r"<[^>]+>", " ", r.text)
        texte = re.sub(r"\s+", " ", texte).strip()
        if not texte or "ServiceException" in r.text:
            lignes.append(f"    [--] {format_info} : reponse vide ou exception")
            continue
        lignes.append(f"    [OK] {format_info} — {len(texte)} caracteres")
        lignes.append(f"       {texte[:600]}")
        return


def _vocabulaire(lignes, url, typenames, bbox, versions, connu, champs_cibles):
    """Valeurs distinctes prises par les champs de classification.

    Savoir qu'un champ s'appelle "c_gito" ne sert a rien tant qu'on ignore ce
    qu'il contient. Or c'est de ce vocabulaire que depend la distinction la
    plus utile du jeu : un gite filonien est une *source* d'or, un ancien
    travail alluvionnaire est une *preuve* qu'on en a extrait la. Confondre les
    deux rend toute validation du modele circulaire.
    """
    valeurs: dict[str, dict[str, int]] = {}
    total = 0

    for typename in typenames:
        version, indice = connu
        _etq, bbox_param, srs = _bbox_variantes(bbox)[indice]
        n, _apercu, _msg = _essai(url, typename, bbox_param, srs, version, sortie_json=False)
        if n <= 0:
            continue
        # Reprendre la reponse complete : _essai ne rend qu'un apercu.
        params = {"SERVICE": "WFS", "VERSION": version, "REQUEST": "GetFeature",
                  "typeName": typename, "BBOX": bbox_param, "srsName": srs,
                  "maxFeatures": "400"}
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT,
                             headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
        except requests.RequestException as exc:
            lignes.append(f"    [--] {typename} : {type(exc).__name__}")
            continue

        from .sources import gml
        for feat in gml.parse(r.text, bbox_attendue=bbox):
            total += 1
            for cle, valeur in (feat.get("properties") or {}).items():
                if champs_cibles and not any(c in cle.lower() for c in champs_cibles):
                    continue
                texte = str(valeur).strip()
                if not texte or texte in ("0", "-"):
                    continue
                valeurs.setdefault(cle, {})
                valeurs[cle][texte] = valeurs[cle].get(texte, 0) + 1

    if not valeurs:
        lignes.append("    [--] aucun vocabulaire lisible")
        return

    lignes.append(f"    {total} occurrence(s) depouillee(s)")
    for cle in sorted(valeurs):
        distinctes = sorted(valeurs[cle].items(), key=lambda t: -t[1])
        lignes.append(f"    -- {cle} ({len(distinctes)} valeur(s) distincte(s)) --")
        for texte, nombre in distinctes[:14]:
            lignes.append(f"       {nombre:>4}  {texte[:70]}")
        if len(distinctes) > 14:
            lignes.append(f"       ... {len(distinctes) - 14} autre(s)")


def _lithologie_en_clair(lignes) -> None:
    """Montre ce que la carte au millionieme dit vraiment, zone par zone.

    Le controle du 13/09 a mis ce point a nu. Sur le Gardon d'Anduze, qui draine
    le socle des Cevennes, *aucun* troncon ne recoit d'indice lithologique : 344
    sur 596 n'ont aucun indice du tout. Sur le Salat, 364 sur 697. A
    Saint-Yrieix au contraire, les 633 troncons en ont un, dont 494 par la
    seule lithologie — et c'est toute l'avance de cette zone.

    Deux lectures possibles, et une seule est vraie. Ou bien les Cevennes ne
    sont pas du socle, ce qui est faux. Ou bien la description que publie
    LITHO_1M_SIMPLIFIEE n'y contient aucun des mots que le classement cherche.
    Le seul moyen de trancher est de lire ces descriptions.
    """
    from .config import Config
    from .sources.geology import classify, fetch_formations

    cfg = Config.load(None)
    litho = cfg.section("lithology")
    from .controle import ZONES

    for zone in ZONES:
        bbox = tuple(float(v) for v in zone["bbox"].split(","))
        lignes.append(f"  {zone['nom']}")
        lignes.append(f"    emprise {zone['bbox']}")
        try:
            couche = fetch_formations(cfg, bbox, "EPSG:2154")
        except Exception as exc:  # noqa: BLE001 - sonde : tout echec est une reponse
            lignes.append(f"    [--] {type(exc).__name__} : {str(exc)[:120]}")
            lignes.append("")
            continue

        if not len(couche):
            lignes.append("    [--] aucune formation renvoyee")
            lignes.append("")
            continue

        # Une description par classe et par libelle, avec le nombre de polygones.
        vues: dict[str, list[str]] = {}
        for classe, libelle in zip(couche.classes, couche.labels):
            vues.setdefault(classe, [])
            if libelle not in vues[classe]:
                vues[classe].append(libelle)

        lignes.append(f"    {len(couche)} polygone(s), {len(vues)} classe(s)")
        for classe in sorted(vues, key=lambda c: -len(vues[c])):
            lignes.append(f"    -- {classe} ({len(vues[classe])} description(s) distincte(s))")
            for libelle in vues[classe][:6]:
                lignes.append(f"         {libelle[:96]}")
        lignes.append("")

    lignes.append("  Mots cherches par le classement, dans l'ordre ou ils sont testes :")
    for niveau, mots in (("source_forte", litho.get("primary_source", {}).get("strong", [])),
                         ("placer", litho.get("placer_host", [])),
                         ("source_moderee", litho.get("primary_source", {}).get("moderate", [])),
                         ("defavorable", litho.get("unfavourable", []))):
        lignes.append(f"    {niveau:<16}{', '.join(mots)[:160]}")
    lignes.append("")
    lignes.append("  Une description rangee en « neutre » ou « inconnu » alors que la roche")
    lignes.append("  est du socle designe le mot manquant. C'est une correction de")
    lignes.append("  vocabulaire, pas de modele.")


# Combinaisons de filtres Hub'Eau, de la plus large a celle qu'emploie le
# module. Le controle a renvoye zero station sur les quatre zones alors que la
# sonde precedente comptait 409 analyses sur l'emprise du Salat et 50 810
# enregistrements sur support sediment : c'est donc le *croisement* des filtres
# qui echoue, ou le filtre d'unite qui rejette tout. Ces essais disent lequel.
QUALITE = "https://hubeau.eaufrance.fr/api/v2/qualite_rivieres/analyse_pc"
BBOX_SALAT = "1.00,42.90,1.30,43.10"

PISTES_GEOCHIMIE = [
    ("emprise seule",
     {"bbox": BBOX_SALAT, "size": "1"},
     "combien d'analyses, tous parametres et tous supports confondus"),
    ("emprise + arsenic",
     {"bbox": BBOX_SALAT, "libelle_parametre": "Arsenic", "size": "3",
      "fields": "code_support,libelle_support,symbole_unite,resultat,libelle_station"},
     "409 au dernier passage : sur quel SUPPORT, et dans quelle UNITE ?"),
    ("emprise + sediment",
     {"bbox": BBOX_SALAT, "code_support": "6", "size": "3",
      "fields": "libelle_parametre,symbole_unite,resultat,libelle_station"},
     "y a-t-il seulement des analyses de sediment sur cette emprise ?"),
    ("emprise + sediment + arsenic",
     {"bbox": BBOX_SALAT, "code_support": "6", "libelle_parametre": "Arsenic",
      "size": "3", "fields": "symbole_unite,resultat,libelle_station"},
     "LA requete du module. Elle renvoie zero : ce test dit si c'est le "
     "croisement des filtres ou l'absence de station"),
    ("departement + sediment, quels parametres",
     {"code_departement": "87", "code_support": "6", "size": "5",
      "fields": "libelle_parametre,symbole_unite,resultat"},
     "50 810 enregistrements ici : de quoi sont-ils faits, et en quelles "
     "unites ? le module rejette toute unite hors d'une liste ecrite sans "
     "verification"),
    ("departement + sediment + arsenic",
     {"code_departement": "87", "code_support": "6", "libelle_parametre": "Arsenic",
      "size": "3", "fields": "symbole_unite,resultat,libelle_station,longitude,latitude"},
     "l'arsenic est-il analyse sur sediment, a l'echelle ou la donnee est "
     "abondante ?"),
    ("departement + sediment + arsenic total",
     {"code_departement": "87", "code_support": "6",
      "libelle_parametre": "Arsenic total", "size": "3",
      "fields": "symbole_unite,resultat,libelle_station"},
     "le libelle exact est peut-etre suffixe"),
]


def executer(chemin: str | Path) -> Path:
    lignes = ["=" * LARGEUR, "SONDE DES SERVICES".center(LARGEUR), "=" * LARGEUR,
              f"  code {version_du_code()}   "
              f"passage du {datetime.datetime.now():%d/%m/%Y a %Hh%M}",
              "", "Objectif : etablir ce que les services publient reellement, et sous",
              "quelle combinaison de version, d'axes et de format ils repondent.",
              "Ce que la documentation annonce s'est revele faux trois fois sur trois."]

    # ------------------------------------------------- A. catalogues
    _section(lignes, "A. CATALOGUES — ce que les services publient")
    lignes.append("")
    _catalogue(lignes, "Geoplateforme IGN", "https://data.geopf.fr/wfs/ows", "2.0.0")
    lignes.append("")

    lignes.append("  Points d'entree BRGM (un seul est documente, les autres sont des")
    lignes.append("  hypotheses sur la diffusion de la geochimie de l'Inventaire minier) :")
    lignes.append("")
    for libelle, url in ENDPOINTS_BRGM:
        _catalogue(lignes, f"BRGM {libelle}", url, "1.1.0", par_famille=18)
        lignes.append("")

    # ------------------------------------------------- B. fonds de carte
    _section(lignes, "B. FONDS DE CARTE — verification des couches WMTS")
    lignes.append("  La carte reference cinq fonds par des noms codes en dur, jamais")
    lignes.append("  verifies : une couche renommee donne des tuiles vides sans erreur.")
    lignes.append("")
    _capacites_wmts(lignes, WMTS_IGN)

    # ------------------------------------------------- C. sources en service
    _section(lignes, "C. SOURCES EN SERVICE — controle de non-regression")
    lignes.append("")
    _balayer(lignes, "https://data.geopf.fr/wfs/ows",
             ["BDTOPO_V3:troncon_hydrographique"], BBOX_SERREE, connu=CONNU_IGN)
    lignes.append("")
    _balayer(lignes, "https://geoservices.brgm.fr/geologie",
             ["LITHO_1M_SIMPLIFIEE", "C50_L_DIVERS"], BBOX_SERREE,
             versions=("1.0.0", "1.1.0", "2.0.0"), connu=CONNU_BRGM)
    lignes.append("")
    lignes.append("  Gites et mines (emprise large, ces objets sont rares) :")
    _balayer(lignes, "https://geoservices.brgm.fr/geologie",
             ["GITES_PT", "MINES_PT"], BBOX_LARGE,
             versions=("1.0.0", "1.1.0", "2.0.0"), connu=CONNU_BRGM)

    # ------------------------------------------------- D. pistes WFS
    _section(lignes, "D. PISTES WFS — couches utiles non encore exploitees")
    lignes.append("")
    lignes.append("  Geoplateforme IGN :")
    for typename, usage in PISTES_IGN:
        lignes.append(f"    . {typename} — {usage}")
    lignes.append("")
    _balayer(lignes, "https://data.geopf.fr/wfs/ows",
             [t for t, _ in PISTES_IGN], BBOX_SERREE, connu=CONNU_IGN)

    lignes.append("")
    lignes.append("  BRGM (hypotheses de nommage pour la geochimie) :")
    for typename, usage in PISTES_BRGM:
        lignes.append(f"    . {typename} — {usage}")
    lignes.append("")
    _balayer(lignes, "https://geoservices.brgm.fr/geologie",
             [t for t, _ in PISTES_BRGM], BBOX_LARGE,
             versions=("1.0.0", "1.1.0"), connu=CONNU_BRGM)

    lignes.append("")
    lignes.append("  Autres points d'entree BRGM :")
    for url, typename, usage in PISTES_BRGM_AUTRES:
        lignes.append(f"    . {typename} ({url.rsplit('/', 1)[-1]}) — {usage}")
    lignes.append("")
    for url, typename, _usage in PISTES_BRGM_AUTRES:
        _balayer(lignes, url, [typename], BBOX_LARGE,
                 versions=("1.0.0", "1.1.0"), connu=CONNU_BRGM)

    # ------------------------------------------------- D bis. geochimie
    _section(lignes, "D bis. GEOCHIMIE — pourquoi la requete revient vide")
    lignes.append("  Le controle a renvoye zero station sur les quatre zones, alors que")
    lignes.append("  la sonde comptait 409 analyses sur l'emprise du Salat et 50 810")
    lignes.append("  enregistrements sur support sediment. C'est donc le croisement des")
    lignes.append("  filtres qui echoue, ou le filtre d'unite qui rejette tout.")
    lignes.append("")
    for libelle, params, usage in PISTES_GEOCHIMIE:
        _sonder_rest(lignes, f"Hub'Eau — {libelle}", QUALITE, params, usage)
        lignes.append("")

    # ------------------------------------------------- D ter. lithologie
    _section(lignes, "D ter. LITHOLOGIE — ce que le millionieme dit vraiment")
    lignes.append("  Sur le Gardon d'Anduze, qui draine le socle des Cevennes, AUCUN")
    lignes.append("  troncon ne recoit d'indice lithologique. A Saint-Yrieix, 494 sur 633")
    lignes.append("  en recoivent un, et c'est toute l'avance de cette zone. Ou bien les")
    lignes.append("  Cevennes ne sont pas du socle, ou bien le vocabulaire du classement")
    lignes.append("  ne reconnait pas la description publiee.")
    lignes.append("")
    _lithologie_en_clair(lignes)

    # ------------------------------------------------- E. vocabulaire
    _section(lignes, "E. VOCABULAIRE DES GITES ET MINES")
    lignes.append("  Connaitre le nom d'un champ ne sert a rien tant qu'on ignore ce qu'il")
    lignes.append("  contient. La distinction decisive est celle-ci : un gite filonien est")
    lignes.append("  une SOURCE d'or, un ancien travail alluvionnaire est une PREUVE qu'on")
    lignes.append("  en a extrait sur place. Les confondre rend toute validation du modele")
    lignes.append("  circulaire, puisque le score utilise deja les gites en entree.")
    lignes.append("")
    _vocabulaire(lignes, "https://geoservices.brgm.fr/geologie",
                 ["GITES_PT", "MINES_PT"], BBOX_LARGE,
                 ("1.0.0", "1.1.0"), CONNU_BRGM,
                 champs_cibles=("type", "morpho", "gito", "group", "subst",
                                "statut", "exploit", "taille", "potentiel",
                                "production", "ressource", "unite"))

    lignes.append("")
    lignes.append("  Depouillement EXHAUSTIF, sans filtre de champ. La periode")
    lignes.append("  d'exploitation est demandee et n'apparait dans aucun champ releve")
    lignes.append("  jusqu'ici : ce passage sans filtre tranche la question, en montrant")
    lignes.append("  tout ce que le service publie sur une mine, date ou non.")
    lignes.append("")
    _vocabulaire(lignes, "https://geoservices.brgm.fr/geologie",
                 ["MINES_PT", "MINES_EMP"], BBOX_LARGE,
                 ("1.0.0", "1.1.0"), CONNU_BRGM, champs_cibles=None)

    lignes.append("")
    lignes.append("  Tentative de decodage par le WMS. Le WFS ne livre que des codes")
    lignes.append("  numeriques ; un serveur WMS applique ses propres modeles de mise en")
    lignes.append("  forme et renvoie parfois ces memes champs en clair.")
    lignes.append("")
    for couche in ("GITES_PT", "MINES_PT"):
        lignes.append(f"  {couche} :")
        _getfeatureinfo(lignes, "https://geoservices.brgm.fr/geologie", couche, BBOX_LARGE)
        lignes.append("")

    # ------------------------------------------------- F. API REST
    _section(lignes, "F. API REST")
    lignes.append("")
    for libelle, url, params, usage in PISTES_REST:
        _sonder_rest(lignes, libelle, url, params, usage)
        lignes.append("")

    lignes += ["=" * LARGEUR,
               "Rapport a renvoyer tel quel, y compris les sections en echec :",
               "un service qui refuse renseigne autant qu'un service qui repond.",
               ""]

    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin
