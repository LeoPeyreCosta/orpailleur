# Utilisation

## Installation

**Le plus simple** : double-cliquer `Lancer Orpailleur.command` (macOS,
Linux) ou `Lancer Orpailleur.bat` (Windows). Le premier lancement installe
l'environnement Python et les dépendances Node — compter une à deux minutes —
puis ouvre la carte dans le navigateur. Laisser la fenêtre du terminal ouverte
tant que la carte sert ; la fermer arrête le serveur.

**À la main** :

```bash
# Moteur d'analyse (Python 3.9+)
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows : .venv\Scripts\pip

# Carte web (Node 16+)
npm install
npm start                                      # puis http://localhost:8080
```

Aucune dépendance à GDAL : l'altimétrie passe par le service de calcul de la
Géoplateforme plutôt que par le téléchargement de dalles de MNT, ce qui évite
plusieurs gigaoctets et une installation pénible sous Windows.

Le lanceur `./orp` trouve l'interpréteur du projet tout seul : ni environnement
virtuel à activer, ni hésitation entre `python` et `python3`.

## Depuis la carte

**Sélectionner une zone sur la carte**, tracer un rectangle au glisser, puis
**Lancer l'analyse**. L'avancement s'affiche en direct et le résultat se charge
tout seul à la fin. L'emprise est limitée à 0,35° de côté (~27 km) : au-delà,
l'analyse dure des dizaines de minutes et sature le service altimétrique.

Le serveur Express (`server/server.js`) lance l'analyse Python dans un
sous-processus, relaie son journal à la page et dépose le résultat dans
`front/data/`.

### Ce que montre la carte

- **Fonds IGN** : plan, orthophoto actuelle, et surtout les couches
  historiques — **photos aériennes 1950-1965**, **carte d'état-major
  (1820-1866)**.
- **Comparateur temporel** : une poignée verticale glissante superpose deux
  époques. C'est le meilleur outil de reconnaissance à distance : les
  paléo-chenaux, bras morts et anciens chantiers d'orpaillage sont souvent
  lisibles sur les vues de 1950 et effacés aujourd'hui par l'enrésinement et le
  recalibrage des cours d'eau.
- **Curseurs de pondération** : reclassent tout le réseau en direct, sans
  appel serveur — les sous-scores sont déjà dans le fichier.
- **Fiche par tronçon** : score, confiance, **rive à prospecter**, l'indice
  amont *nommé* (« ancienne mine aurifère à 3,2 km — nom_gite=Lauriéras »),
  sinuosité, pentes locale et amont, largeur estimée, chevelu amont, altitude.
- **Gîtes et anciennes mines** en surimpression : cercle pour un gîte, carré
  pour une mine, doré pour l'or. Voir d'où vient la note vaut mieux que la
  déduire.

### Les analyses enregistrées

Chaque analyse lancée depuis la carte écrit un fichier dans `front/data/`, et
le menu **Analyses enregistrées** permet d'y revenir sans rien recalculer — ce
qui compte, puisqu'une analyse coûte plusieurs minutes d'appels réseau. Le menu
affiche la date, le nombre de tronçons et le nombre de cibles, lus dans les
métadonnées du fichier, plutôt qu'un nom de fichier horodaté illisible.

Les analyses se suppriment depuis l'interface ; sans cela, chacune laisserait
plusieurs mégaoctets pour toujours. Le jeu de démonstration est protégé : il est
versionné et sert de repli quand le dossier est vide ou que le serveur est
absent. C'est une analyse réelle du district aurifère de Saint-Yrieix-la-Perche
et de l'Isle (`--bbox 1.04,45.48,1.26,45.58`) ; ses sources et leurs licences
sont indiquées dans le README.

### Le millésime des fonds photographiques

Un bandeau sous la carte donne la période du fond affiché, et les deux périodes
côte à côte quand le comparateur est actif — c'est l'information décisive quand
on cherche un paléo-chenal : *de quand date ce que l'on regarde ?*

Les fonds historiques ont une période nette (1950-1965, 1820-1866). La **photo
aérienne actuelle n'en a pas** : c'est une mosaïque de campagnes
départementales, et l'année change d'un département à l'autre à l'intérieur de
la même couche. Le bandeau affiche donc « millésimes variés » et renvoie au
[tableau officiel des dates de prise de vue](https://data.geopf.fr/annexes/ressources/fiches/photographies-aeriennes-RVB/geoportail_dates_des_prises_de_vues_aeriennes-RVB.pdf).

Mieux serait d'afficher l'année tuile par tuile, ce qui suppose que l'IGN
publie une dimension temporelle sur la couche ou une couche de dates
interrogeable. Rien ne garantit que ce soit le cas — la carte de Cassini a déjà
été retirée pour avoir reposé sur un identifiant de couche supposé. `./orp
sonder` vérifie donc les deux mécanismes sur les capacités WMTS réelles.

## En ligne de commande

| Commande | Rôle |
|---|---|
| `./orp analyser --bbox …` | analyse une emprise et écrit le GeoJSON et le rapport |
| `./orp verifier-sources --bbox …` | vérifie que les services distants répondent |
| `./orp diagnostic --sortie diagnostic.txt` | teste chaque service, exécute une analyse réduite, liste les couches publiées si un nom de couche est erroné |
| `./orp sonder --sortie sonde.txt` | inventorie ce que les services publient réellement |
| `./orp controler` | analyse les quatre zones de référence et compare les résultats |
| `./orp valider --entree …` | confronte le modèle aux anciens travaux alluvionnaires du BRGM |
| `./orp valider-terrain` | découpe des fenêtres autour des témoins d'orpaillage et mesure leur rang |
| `./orp reponderer …` | rejoue une pondération sans réseau, ou mesure l'apport de chaque critère |

```bash
# Analyser une emprise (minlon,minlat,maxlon,maxlat en degrés WGS84)
./orp analyser \
    --bbox 1.04,45.48,1.26,45.58 \
    --sortie front/data/saint-yrieix.geojson \
    --rapport front/data/saint-yrieix.txt
```

| Option d'`analyser` | Effet |
|---|---|
| `--longueur-troncon 100` | tronçons plus fins (analyse plus longue) |
| `--sans-geologie` | ignore le BRGM ; les poids restants sont renormalisés |
| `--sans-altimetrie` | analyse rapide, sans aucun critère de pente |
| `--config mon.yml` | pondération et sources personnalisées |
| `-v` | journal détaillé |

### Sonder les services

`./orp sonder` inventorie ce que les services publient réellement — catalogues
de couches, identifiants WMTS, vocabulaire des nomenclatures, API REST — et
sous quelle combinaison de version, d'ordre d'axes et de format ils répondent.
Ce que la documentation annonce s'est révélé faux trois fois sur trois dans ce
projet. Le service du BRGM tourne sous MapServer et ne sert pas de JSON : le
client bascule automatiquement en GML, et plusieurs noms de couches sont essayés
dans l'ordre. Si aucun ne répond, le score géologique est neutralisé plutôt que
de faire échouer l'analyse.

### Évaluer le modèle

```bash
./orp valider --entree front/data/saint-yrieix.geojson
```

Confronte le modèle aux **anciens travaux alluvionnaires** connus du BRGM :
des endroits où l'on a réellement extrait de l'or du lit.

Le piège de tout auto-test est ici la circularité, puisque le score utilise
les gîtes en entrée. La commande l'évite de deux façons. Elle sépare les rôles
— un gîte filonien est une *source*, information dont le modèle se sert
légitimement ; un travail alluvionnaire est une *preuve*, qui doit rester hors
du calcul. Et elle évalue par défaut le facteur `piegeage` seul, qui ne doit
rien à la géologie : s'il classe les anciens travaux au-dessus du lot, la
géomorphologie capte quelque chose de réel.

Le compte rendu donne le rang médian des témoins (0,5 = hasard) et le gain par
rapport au hasard dans le décile supérieur — et rappelle qu'en dessous d'une
dizaine de témoins, rien n'est statistiquement fondé.

### Zones de contrôle

`./orp controler` analyse quatre emprises documentées pour confronter le modèle
à ce qui est connu — dont une **zone stérile** sur la craie du Bassin parisien,
sans laquelle on ne mesure que sa capacité à dire oui. La commande produit
`controle.txt` : les quatre analyses, leur validation, un tableau comparatif et
un verdict. Voir [`ZONES_TEST.md`](../ZONES_TEST.md).

### Essayer une pondération sans tout recalculer

```bash
./orp reponderer --poids confluence=0.20 --poids slope_break=0.14
```

Quelques secondes, contre près de deux heures pour une passe complète — et
aucun appel réseau. Les sous-scores ne dépendent pas des poids : ils sont déjà
dans les fenêtres déposées par `valider-terrain`, et rejouer une pondération
n'est que de l'arithmétique. Le rapport donne la pondération de référence et la
variante côte à côte, avec le test des signes par cours d'eau **et par région**.

C'est la lecture par région qui compte : deux rivières d'un même massif
partagent la géologie amont, les gîtes et le fond géochimique, donc ne font pas
deux observations indépendantes.

```bash
./orp reponderer --ablation
```

L'ablation retire chaque critère à son tour et mesure ce qu'on y perd. Ce n'est
pas du réglage : on ne retient pas le meilleur, on **attribue**. La question
« quel indice porte le signal » oriente l'investissement — d'autres traceurs
géochimiques si c'est l'arsenic mesuré, un meilleur inventaire si ce sont les
gîtes déduits.

**Attention aux essais répétés.** Chaque pondération essayée est un degré de
liberté dépensé : en tester vingt et retenir la meilleure produit un p autour
de 1/20 par le seul hasard. Le p affiché ne vaut que pour *une* hypothèse posée
d'avance. C'est pourquoi les hypothèses sont consignées dans
[`hypotheses.md`](hypotheses.md), **écrites avant d'être lancées** : git
horodate, et une prédiction ajoutée après coup se voit.

## Configuration

Tout est dans [`config/sources.yml`](../config/sources.yml) : points d'accès des
services, tailles de fenêtres d'analyse, distances caractéristiques, poids du
modèle, et surtout les **signatures lithologiques** — les motifs recherchés dans
les descriptions BRGM pour classer une formation en source primaire potentielle,
en matériau de placer, ou en terrain défavorable.

Les témoins d'orpaillage utilisés par `valider-terrain` sont dans
[`config/temoins_orpaillage.csv`](../config/temoins_orpaillage.csv), avec leur
source et leur fiabilité. Leurs coordonnées sont volontairement vides : la
commande les géocode à la commune et les rattache au cours d'eau **nommé** le
plus proche.

## Tests

```bash
python -m pytest                               # les 19 cas de non-régression
python tests/test_regressions.py               # les mêmes, avec le détail de chaque vérification
python tests/banc_synthetique.py               # chaîne complète hors ligne (~1 min 30)
```

`test_regressions.py` rejoue les défaillances survenues sur données réelles.
Le banc synthétique ne les avait pas vues, parce qu'il fabriquait des données
trop propres — géométries en deux dimensions, natures toutes identiques,
largeurs constantes. C'est exactement ce que ces cas couvrent.

`banc_synthetique.py` construit un terrain synthétique (un bief amont raide
sur micaschistes à filons de quartz, une rupture de pente, puis un bief aval
calme et méandriforme sur alluvions) et fait tourner toute la chaîne sans
réseau. Ce réseau est fictif : sa sortie va dans `tests/sortie/`, ignoré par
git, et non dans `front/data/`, pour ne jamais s'afficher sur un vrai fond de
carte où il ne suivrait aucun cours d'eau.
