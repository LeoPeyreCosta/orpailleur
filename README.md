# Orpailleur

[![Tests](https://github.com/LeoPeyreCosta/orpailleur/actions/workflows/tests.yml/badge.svg)](https://github.com/LeoPeyreCosta/orpailleur/actions/workflows/tests.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB)
![Licence MIT](https://img.shields.io/badge/licence-MIT-green)

Outil de **ciblage des tronçons de cours d'eau propices aux dépôts d'or
alluvionnaire**, pour la France métropolitaine, à partir des seules données
publiques de l'IGN et du BRGM.

Le principe tient en une phrase : *la géomorphologie dit **où** l'or se dépose,
la géologie dit **s'il y a** quelque chose à déposer.* L'outil croise les deux
sur tout un réseau hydrographique, découpe les cours d'eau en tronçons de
quelques centaines de mètres, et attribue à chacun un score explicable. Il ne
prédit pas de l'or : il classe des tronçons par vraisemblance, pour concentrer
le temps de terrain là où la physique du transport sédimentaire est favorable.

**[Démonstration en ligne](https://leopeyrecosta.github.io/orpailleur/)** — la
carte, sur une analyse réelle du district aurifère de Saint-Yrieix-la-Perche
(Haute-Vienne et Dordogne), traversé par l'Isle entre Jumilhac-le-Grand et Le
Chalard. Le calcul d'une nouvelle zone interroge les services de l'IGN et du
BRGM et s'exécute en local.

![La carte : tronçons colorés par score, classement des cibles, curseurs de pondération](docs/capture-carte.jpg)

## En bref

- **Un pipeline géospatial en Python** (shapely, pyproj, numpy) qui assemble
  des sources publiques hétérogènes : hydrographie et altimétrie de l'IGN
  (Géoplateforme), géologie, gîtes et anciennes mines du BRGM, analyses de
  sédiments de Hub'Eau, géocodage de l'API Adresse.
- **Des clients faits pour des services capricieux** : WFS servi en JSON ou en
  GML selon le serveur, noms de couches essayés dans l'ordre, critère déclaré
  *inconnu* plutôt que nul quand une source ne répond pas, et des commandes de
  diagnostic qui vérifient ce que les services publient vraiment.
- **Un score explicable** : onze sous-scores exportés séparément, combinés en
  deux facteurs (*disponibilité × piégeage*), et une pondération que la carte
  rejoue instantanément, sans relancer de calcul.
- **Une validation qui cherche à se réfuter** : zones de contrôle dont une
  stérile, témoins indépendants des entrées du modèle, hypothèses écrites
  *avant* d'être testées — y compris celle qui montre qu'à l'intérieur d'une
  rivière, le modèle ne fait pas mieux que la pente seule.
- **Une carte web** (Leaflet, JavaScript sans framework) servie par Express,
  qui lance l'analyse Python en sous-processus et en relaie l'avancement.
- **19 tests de non-régression**, chacun tiré d'une panne constatée sur
  données réelles.

## Comment ça marche

```
réseau hydrographique ─┐
   (BD TOPO, OSM)      ├─► orientation par le MNT ─► brins continus ─► tronçons de 200 m
altimétrie (RGE ALTI) ─┘                                                     │
                                                                             ▼
géologie, gîtes, mines (BRGM) ─┐                                  11 critères dans [0, 1]
arsenic des sédiments (Hub'Eau)┴────────────────────────────────────────────►│
                                                                             ▼
                                score = piégeage × (0,12 + 0,88 × disponibilité)
                                                                             │
                                                                             ▼
                                         GeoJSON + rapport ─► carte Leaflet
```

- **Disponibilité** — *de l'or peut-il arriver ici ?* Gîte, ancienne mine ou
  formation favorable dans le bassin amont, arsenic anormal dans le sédiment,
  faille à proximité.
- **Piégeage** — *s'en dépose-t-il ici ?* Rupture de pente, intrados de
  méandre, chute de puissance spécifique, confluence, élargissement après un
  étranglement, vallée encaissée, lit sur alluvions.

Le **produit** des deux facteurs empêche une belle géométrie de compenser
l'absence de toute source : dans une version additive, un tronçon sans aucune
source amont dépassait le seuil de cible. Les critères de piégeage sont
combinés par une **moyenne de puissance** : un méandre **ou** une rupture de
pente suffit à piéger l'or, il ne faut pas exiger les huit mécanismes à la
fois.

Le détail des critères, de leurs seuils et de leurs fondements est dans
[`docs/MODELE.md`](docs/MODELE.md).

## Ce que la validation établit, et ce qu'elle n'établit pas

| échelle | ce qui la teste | verdict |
|---|---|---|
| **région** — y a-t-il de l'or ici ? | 4 zones de contrôle, dont une stérile (`controler`) | **établi** : l'Eure crayeuse plafonne à 0,20, les zones aurifères montent bien plus haut |
| **tronçon dans sa rivière** — où sur ce cours d'eau ? | 48 témoins d'orpaillage | **indiscernable de la pente locale seule** |
| **200 m** — quel banc de graviers ? | rien | **non testé** |

Sur la ligne du milieu, le rang médian des témoins est de 0,761 sur 31 cours
d'eau, nettement au-dessus du hasard (0,5). Mais **la pente locale seule
obtient 0,828**, et témoin par témoin le modèle l'emporte sur 13 cours d'eau
contre 18 : aucun écart n'est significatif. Deux biais l'expliquent : tous les
témoins sont en pays aurifère (la disponibilité n'a aucun contraste à
exploiter), et ce sont des sites d'orpaillage de loisir, donc plats et
accessibles par construction.

Ce résultat négatif a été prédit avant d'être mesuré ; le raisonnement, les
essais dépensés et les seuils corrigés en conséquence sont dans
[`docs/hypotheses.md`](docs/hypotheses.md). Ce qui débloquerait la suite :
des relevés de terrain précis, **avec autant de négatifs que de positifs** sur
les mêmes rivières — une donnée que personne ne publie.

## Démarrage

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows : .venv\Scripts\pip
npm install
npm start                                      # http://localhost:8080
```

Puis, sur la carte : **Sélectionner une zone**, tracer un rectangle, **Lancer
l'analyse** (cinq à dix minutes, l'avancement s'affiche en direct). Un lanceur
à double-cliquer fait tout cela d'un coup : `Lancer Orpailleur.bat` sous
Windows, `Lancer Orpailleur.command` sous macOS et Linux. Aucune dépendance à
GDAL.

En ligne de commande :

```bash
./orp verifier-sources --bbox 1.19,45.45,1.21,45.47      # les services répondent-ils ?
./orp analyser --bbox 1.04,45.48,1.26,45.58 \
               --sortie front/data/saint-yrieix.geojson   # analyse d'une emprise
./orp controler                                           # les quatre zones de contrôle
./orp reponderer --ablation                               # quel critère porte le signal ?
```

Toutes les commandes et options sont décrites dans
[`docs/UTILISATION.md`](docs/UTILISATION.md).

## Tests

```bash
.venv/bin/pip install pytest
python -m pytest                     # 19 cas de non-régression, quelques secondes
python tests/banc_synthetique.py     # chaîne complète hors ligne, sur un terrain synthétique
```

Les cas de non-régression rejouent des pannes réellement rencontrées : des
géométries 3D de la BD TOPO mélangées à du 2D reconstruit, la largeur d'un
étang prise pour celle du ruisseau, un fleuve jugé sur les six derniers
kilomètres de son bassin, une mesure d'arsenic au niveau du fond régional qui
annulait un gîte recensé… Le banc synthétique ne les avait pas vues, parce
qu'il fabriquait des données trop propres. Son réseau est fictif : sa sortie
va dans `tests/sortie/`, jamais sur la carte.

## Organisation du code

```
orpailleur/
  sources/      clients des services : BD TOPO, RGE ALTI, BRGM (WFS/GML), Hub'Eau, bassins versants
  geom/         graphe du réseau, chaînage, segmentation, morphométrie, profils, encaissement
  scoring/      critères élémentaires et agrégation à deux facteurs
  pipeline.py   orchestration complète d'une analyse
  export.py     GeoJSON et rapport
  controle.py   zones de contrôle ; validation.py, temoins.py, terrain.py : validation
  rejeu.py      rejouer une pondération sans réseau, ablation
  diagnostic.py, sonde.py   vérifier ce que les services publient réellement
  cli.py        ligne de commande (./orp)
config/         sources, poids, signatures lithologiques, témoins d'orpaillage
front/          carte Leaflet (Leaflet servi en local)
server/         serveur Express : fichiers statiques, lancement et suivi des analyses
tests/          non-régression et banc d'essai synthétique hors ligne
docs/           modèle, utilisation, journal des hypothèses
```

## Limites principales

- **L'inventaire du BRGM recense des gisements en roche, pas des placers** :
  1 gîte aurifère sur 14 sur le Salat, 0 sur 24 sur le Gardon d'Anduze, deux
  rivières pourtant orpaillées. Le modèle favorise donc les districts
  filoniens ; l'arsenic mesuré dans les sédiments compense en partie.
- À l'intérieur d'une rivière, le score ne classe pas mieux que la pente seule
  (voir la validation ci-dessus) : il se lit comme un **rang** parmi les
  tronçons voisins, pas comme une probabilité.
- La géologie au 1/50 000 ne couvre pas tout le territoire ; à défaut, la carte
  au 1/1 000 000 est bien plus grossière.
- L'outil ignore le volet réglementaire : la prospection en cours d'eau relève
  du code minier et d'arrêtés préfectoraux, et demande l'accord du
  propriétaire riverain.

La liste complète est à la fin de [`docs/MODELE.md`](docs/MODELE.md).

## Documentation

| Document | Contenu |
|---|---|
| [`docs/MODELE.md`](docs/MODELE.md) | les onze critères, la structure du score, l'arsenic, la hiérarchie des indices amont, les limites |
| [`docs/UTILISATION.md`](docs/UTILISATION.md) | installation, carte, commandes, configuration, tests |
| [`docs/hypotheses.md`](docs/hypotheses.md) | hypothèses écrites avant d'être testées, et leurs verdicts |
| [`REFERENCES.md`](REFERENCES.md) | littérature scientifique, et ce que chaque travail a changé dans le code |
| [`DONNEES.md`](DONNEES.md) | registre des données exploitées, repérées ou écartées, avec le motif |
| [`ZONES_TEST.md`](ZONES_TEST.md) | les quatre zones de contrôle |

## Sources de données

- **IGN — Géoplateforme** : BD TOPO (hydrographie, bassins versants), RGE ALTI
  (altimétrie), fonds de carte et photographies aériennes actuelles et
  historiques.
- **BRGM** : lithologie, failles, gîtes minéraux et anciennes mines.
- **Hub'Eau** : analyses physico-chimiques des sédiments de cours d'eau.
- **API Adresse** : géocodage des communes et recherche de lieu.
- **OpenStreetMap** : repli hydrographique hors couverture BD TOPO.

Les analyses sont produites en local et ignorées par git, à une exception : le
jeu de démonstration (`front/data/demo.geojson` et `demo-gites.geojson`),
produit le 26 novembre 2026 par
`./orp analyser --bbox 1.04,45.48,1.26,45.58`. Ses tronçons sont dérivés de la
BD TOPO® V3 (édition du 15 septembre 2026) et du RGE ALTI® de l'IGN, publiés
sous [Licence Ouverte 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence/).
Ses gîtes et anciennes mines viennent de l'inventaire du BRGM, interrogé sur
`geoservices.brgm.fr`, dont le service déclare *no conditions apply* pour
l'accès et l'usage. Le critère d'arsenic repose sur une station de l'API
Hub'Eau (« L'Isle au Chalard »), dont les
[conditions générales](https://hubeau.eaufrance.fr/page/conditions-generales)
placent les données sous Licence Ouverte Etalab. La carte cite ces sources dans
son bandeau d'attribution.

## Licence

Code sous licence [MIT](LICENSE). [Leaflet](https://leafletjs.com), fourni dans
`front/vendor/leaflet/`, est sous licence BSD 2 clauses.
