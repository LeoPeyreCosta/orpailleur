# Sources de données : exploitées, repérées, écartées

Ce document tient le registre des données susceptibles d'enrichir le modèle.
La commande `orpailleur sonder` teste celles marquées « à vérifier » et dit
lesquelles répondent réellement — aucune documentation ne le garantit, et
l'expérience de ce projet montre que les noms de couches et les formats
annoncés sont souvent faux.

---

## Exploitées

| Source | Ce qu'elle apporte | Accès |
|---|---|---|
| **IGN BD TOPO** `troncon_hydrographique` | réseau hydrographique, largeur de classe, nature | WFS 2.0, `lon,lat`, JSON |
| **IGN RGE ALTI** | altitude ponctuelle : profil en long, sections en travers | API REST `elevation.json` |
| **BRGM `LITHO_1M_SIMPLIFIEE`** | lithologie | WFS 1.0, GML |
| **BRGM `GITES_PT` / `MINES_PT`** | gîtes minéraux et anciennes mines, avec substance | WFS 1.0, GML |
| **BRGM `C50_L_DIVERS`** | objets structuraux linéaires | WFS 1.0, GML |
| **IGN BD TOPO** `surface_hydrographique` | largeur **mesurée** du lit, nature de la surface | WFS 2.0, JSON |
| **IGN BD TOPO** `troncon_de_route` | accessibilité : distance à la voie la plus proche | WFS 2.0, JSON |
| **OpenStreetMap Overpass** | repli hydrographique | API POST |

---

## Repérées, à vérifier

### 1. Géochimie des sédiments de ruisseau (BRGM) — **non diffusée en WFS**

*Sondé le 10/09/2026 : la piste est fermée par cette voie.* Les sept points
d'entrée BRGM testés répondent (`geologie`, `odmgm`, `risques`) ou n'existent
pas (`geochimie`, `mineral`, `inventaire`), et aucun ne publie de couche
géochimique. Les hypothèses de nommage `GEOCHIMIE`, `GEOCHIMIE_SEDIMENT`,
`SEDIMENT_RUISSEAU`, `INVENTAIRE_MINIER`, `ECHANTILLON` renvoient toutes
« TYPENAME doesn't exist in this server ».

Les 345 000 analyses existent, mais restent derrière i-InfoTerre ou une
demande auprès du BRGM. À rouvrir seulement par ce canal.

**Compensation partielle trouvée** : Hub'Eau expose des analyses d'**arsenic**
en cours d'eau — 2 577 rien qu'en Haute-Vienne. L'arsenic est le traceur
classique des minéralisations aurifères. Ce n'est pas de l'or mesuré, mais
c'est un indicateur géochimique réel et librement accessible. Voir §3.

### 1 bis. Ce que le sondage a confirmé utilisable

L'Inventaire minier national a collecté et analysé **plus de 345 000
échantillons** de sédiments de ruisseau et de sols entre 1975 et 1991, couvrant
296 cartes géologiques au 1/50 000, et **restreints aux zones d'intérêt minier :
socle et bassins houillers** — exactement les terrains aurifères. La base
géochimique du BRGM contient environ 300 000 résultats d'analyse. Des campagnes
récentes s'y ajoutent : près de 14 000 échantillons en 2025, dont le Massif
central.

**Pourquoi c'est le gain le plus important possible.** Le critère
`upstream_source` déduit aujourd'hui la présence d'or d'une *lithologie
favorable* ou d'un *gîte recensé à proximité*. Une analyse de sédiment de
ruisseau, c'est **l'or effectivement mesuré dans le drainage**. On passerait
d'un raisonnement indirect à une observation directe — et l'arsenic, traceur
classique des minéralisations aurifères, dessine des traînées de dispersion
d'au moins 2 km en aval.

**Ce qu'il reste à établir** : la diffusion machine. Les géoservices OGC du
BRGM sont documentés (`geoservices.brgm.fr`), et un point d'entrée `odmgm`
existe, mais rien ne dit que la géochimie de l'Inventaire y figure plutôt que
derrière i-InfoTerre. La sonde teste cette hypothèse.

Toutes ces couches Géoplateforme répondent en **WFS 2.0, `lon,lat`, JSON** :

| Couche | Apport |
|---|---|
| ~~`BDTOPO_V3:surface_hydrographique`~~ | **intégrée** — largeur mesurée du lit |
| ~~`BDTOPO_V3:troncon_de_route`~~ | **intégrée** — accessibilité |
| `BDTOPO_V3:plan_d_eau` | redondant : `surface_hydrographique` porte déjà la nature `Retenue` |
| `BDTOPO_V3:noeud_hydrographique` | confluences déclarées, avec liens amont/aval explicites |
| `BDCARTO_V5:troncon_hydrographique` | porte `sens_de_l_ecoulement` — contrôle de mon orientation par l'altitude |

Le BRGM répond en **WFS 1.0, GML** pour `LITHO_1M_SIMPLIFIEE`, `GITES_PT`,
`MINES_PT`, `C50_P_STRUCT`, `SCAN_F_GEOL50_CATALOG`.

**Obstacle non résolu** : la nomenclature des gîtes est diffusée en **codes
numériques** (`c_morpho` vaut 20, 1, 22, 7, 24 ; `c_type` vaut 3, 4, 6, 2, 1)
dont les tables de correspondance ne sont pas publiées. Seul `c_substance` est
en clair (`Au`, `Sb`, `Ti`, `As`). Faute de pouvoir distinguer un gîte filonien
d'un travail alluvionnaire par ce champ, la validation se rabat sur la distance
au lit. La sonde tente désormais un décodage par `GetFeatureInfo` du WMS, qui
applique parfois ses propres modèles de mise en forme.

### 1 ter. Le biais d'inventaire, mesuré

Le contrôle sur zones connues a chiffré ce que la géochimie manquante coûte :

| Zone | Occurrences | dont aurifères |
|---|---|---|
| Saint-Yrieix (district **filonien**) | 34 | **20** |
| Le Salat (première rivière **alluvionnaire** de l'Ariège) | 14 | **1** |
| Le Gardon d'Anduze (rivière d'orpaillage) | 24 | **0** |

L'inventaire recense les **gisements**, c'est-à-dire ce qui a été exploité en
roche. Les placers, exploités par des orpailleurs depuis l'Antiquité sans
concession ni déclaration, n'y figurent pratiquement pas. Le critère de source
amont est donc aveugle là où l'or est justement alluvionnaire.

C'est la limite la plus sérieuse de l'outil, et elle explique pourquoi le
district filonien de Saint-Yrieix ressort devant le Salat. Aucun réglage de
poids ne la corrige : il y faudrait la géochimie des sédiments de ruisseau
(§1), ou les anciens travaux détectés au LiDAR (§2).

### 2. IGN LiDAR HD — priorité haute

MNT à **50 cm de résolution**, sous licence ouverte Etalab 2.0, distribué en
dalles de 1 km. Environ 80 % du territoire métropolitain couvert fin 2025,
couverture complète prévue fin 2026.
[Téléchargement](https://cartes.gouv.fr/telechargement/IGNF_MNT-LIDAR-HD) ·
[Avancement](https://macarte.ign.fr/carte/mThSup/diffusionMNxLiDARHD)

**Trois usages, par ordre de valeur :**

1. **Détection des anciens travaux.** Le LiDAR aéroporté restitue le sol sous
   couvert forestier avec une précision décimétrique et révèle des reliefs
   invisibles au sol : terrasses, remblais, fosses. Les anciens chantiers
   d'orpaillage — souvent gallo-romains en Limousin — laissent des signatures
   de ce type. Un secteur déjà travaillé par les anciens est une confirmation
   directe qu'il y avait de l'or.
2. **Encaissement de la vallée**, aujourd'hui mesuré par sondages ponctuels
   espacés de 10 à 320 m. Un MNT à 50 cm donnerait la section en travers
   complète, et permettrait de mesurer l'épaisseur de remplissage plutôt que
   de l'estimer.
3. **Paléo-chenaux et terrasses alluviales**, qui portent les placiers fossiles
   — ceux que la carte d'état-major et les photos de 1950 laissent deviner.

**Réserve** : les dalles sont volumineuses et le traitement local, ce qui
change le modèle d'exécution de l'outil (aujourd'hui entièrement sur services
distants, sans GDAL). À envisager comme mode optionnel sur une zone restreinte.

### 3. Hub'Eau — hydrométrie et qualité

*Sondé : le service répond.* Attention, il renvoie **HTTP 206** dès que le
résultat est paginé — un succès, que ma première sonde comptait à tort comme un
échec et qui masquait des jeux entiers.

**Qualité des rivières** : 2 577 analyses d'**arsenic** recensées en
Haute-Vienne. Traceur classique des minéralisations aurifères, librement
accessible, et géocodé. C'est la meilleure compensation à l'indisponibilité de
la géochimie BRGM.

**Hydrométrie**

API REST (JSON, GeoJSON, CSV) exposant les hauteurs et débits du réseau
français : débits journaliers et mensuels moyens, débits instantanés maximaux
et minimaux, séries disponibles depuis 1900.
[Portail](https://hydro.eaufrance.fr/) ·
[API](https://www.data.gouv.fr/dataservices/hubeau-hydrometrie)

**Usage** : le critère de puissance spécifique estime aujourd'hui le débit par
la loi de Hack, à partir du chevelu amont cumulé. Un débit mesuré vaudrait
mieux. Les stations étant clairsemées, l'apport le plus réaliste n'est pas de
remplacer l'estimation mais de **la calibrer régionalement** sur les stations
présentes dans l'emprise.

**Encore mieux** : les débits instantanés maximaux (QIX). La littérature
montre que l'or ne transite que pendant de brèves crues disloquant le pavage du
lit — c'est donc le débit de crue, non le module, qui gouverne le transport.

### 4. BD TOPO — routes et chemins

`BDTOPO_V3:troncon_de_route`. Distance de chaque cible à l'accès le plus
proche : une cible excellente à trois heures de marche n'a pas la même valeur
qu'une cible moyenne au bord d'une départementale. Facile, et directement
utile à la préparation d'une sortie.

### 5. BD CARTO — ordre de Strahler

`BDCARTO_V5:noeud_hydrographique` et `cours_d_eau`. La littérature géochimique
utilise l'ordre de Strahler comme substitut de la surface de bassin dans la
correction de dilution. Ce serait un contrôle indépendant de mon estimation par
le chevelu cumulé.

---

## Écartées, et pourquoi

- **Carte géologique harmonisée au 1/50 000 (vecteur)** — la seule couche
  lithologique servie en WFS par `geoservices.brgm.fr/geologie` est
  `LITHO_1M_SIMPLIFIEE`, au millionième, beaucoup trop grossière : trois
  polygones sur une emprise de 13 km. Le 1/50 000 existe mais se télécharge par
  département depuis InfoTerre, ce qui suppose un stockage local.
- **Imagerie Sentinel-2 pour détecter les bancs de graviers** — séduisant sur
  le papier, mais la résolution de 10 m ne distingue pas un banc de graviers
  d'une grève sèche, et l'orthophoto IGN à 20 cm fait déjà mieux à l'œil.
  L'automatiser demanderait un travail de classification sans rapport avec le
  reste de l'outil.
- **Couches de failles BRGM** — aucune couche dédiée n'est publiée par le
  service `geologie`. `C50_L_DIVERS` en contient une partie, mais éparse : six
  objets sur l'emprise de test. Le service `risques` publie bien
  `NEOPAL_FAILLE`, mais ce sont des **failles néotectoniques quaternaires**,
  sans rapport avec les filons hercyniens qui portent l'or en France.
  L'intégrer ajouterait du bruit au critère, pas du signal : la sonde la teste
  pour mémoire, le modèle ne l'utilise pas.
- **`GEOGRAPHICALGRIDSYSTEMS.CASSINI`** — cet identifiant n'existe pas. La
  carte servait des tuiles vides sans aucune erreur depuis l'origine. Les vrais
  identifiants sont `BNF-IGNF_...` et `AN-IGNF_...` ; le premier est
  désormais utilisé. Le sondage a également révélé
  `GEOGRAPHICALGRIDSYSTEMS.ETATMAJOR10`, bien plus fine que la 1/40 000, et
  `GEOGRAPHICALGRIDSYSTEMS.MAPS.SCAN50.1950` — tous deux ajoutés à la carte.
