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
| **OpenStreetMap Overpass** | repli hydrographique | API POST |

---

## Repérées, à vérifier

### 1. Géochimie des sédiments de ruisseau (BRGM) — priorité haute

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

### 3. Hub'Eau — hydrométrie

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
- **Couches de failles BRGM** — aucune couche dédiée n'est publiée par ce
  service. `C50_L_DIVERS` en contient une partie, mais éparse : six objets sur
  l'emprise de test.
