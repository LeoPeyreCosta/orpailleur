# Fondements scientifiques

Ce document rassemble la littérature qui sous-tend le modèle, et dit
explicitement ce qu'elle a changé dans le code. Les critères initiaux
provenaient du savoir empirique des orpailleurs ; plusieurs se sont révélés
justes mais mal formulés une fois confrontés aux travaux publiés.

> **Réserve de méthode.** Ces références ont été identifiées par recherche
> bibliographique et lues au niveau des titres, résumés et notices d'éditeur.
> Les textes intégraux, majoritairement sous accès payant, n'ont pas été
> consultés. Les valeurs numériques reprises ci-dessous doivent être vérifiées
> à la source avant tout usage engageant.

---

## 1. Tri hydraulique et formation des placers

**Slingerland, R. (1984)** — *Role of hydraulic sorting in the origin of
fluvial placers*, Journal of Sedimentary Research 54(1), 137.
[Notice](https://pubs.geoscienceworld.org/sepm/jsedres/article-abstract/54/1/137/97665/Role-of-hydraulic-sorting-in-the-origin-of-fluvial)

Établit que la condition nécessaire à la formation d'un placer est le **tri
sélectif à l'échelle du grain**, par taille et par densité, et non le simple
ralentissement du courant. Introduit l'**équivalence d'entraînement**, distincte
de l'équivalence de chute : les rapports de taille lourd/léger observés sont
jusqu'à quatre fois plus petits que ne le prédisent les lois de sédimentation.

*Conséquence pour le modèle* : conforte l'idée qu'une simple chute de vitesse
ne suffit pas, et que la granulométrie du lit compte. Non encore implémenté —
faute de donnée granulométrique disponible à l'échelle nationale.

**Ore Geology Reviews (2006)** — *Placer formation in gravel-bedded rivers:
a review*.
[Notice](https://www.sciencedirect.com/science/article/abs/pii/S0169136805001101)

Revue de synthèse issue du 26e Congrès international de sédimentologie. Relève
que malgré l'enjeu économique, les études de terrain et expérimentales sur les
processus physiques de mise en place restent peu nombreuses.

## 2. Échelles de concentration

**Day, S.J. & Fletcher, W.K. (1991)** — *Concentration of magnetite and gold at
bar and reach scales in a gravel-bed stream, British Columbia, Canada*,
Journal of Sedimentary Research 61(6), 871.
[Notice](https://pubs.geoscienceworld.org/sepm/jsedres/article-abstract/61/6/871/98321/Concentration-of-magnetite-and-gold-at-bar-and)

Distingue trois échelles de concentration : le **grain**, le **banc (10 à
100 m)** et le **bief (au-delà de 1000 m)**. L'enrichissement s'opère dans les
vides entre les clastes de la charpente graveleuse.

*Conséquence pour le modèle* : la segmentation par défaut à 200 m se situe
entre l'échelle du banc et celle du bief. Le curseur de finesse de la carte
descend à 100 m, ce qui permet de viser l'échelle du banc là où c'est utile.

**Fletcher, W.K. et al. (1991)** — *Transport of magnetite and gold in Harris
Creek, British Columbia, and implications for exploration*, Journal of
Geochemical Exploration.
[Notice](https://www.sciencedirect.com/science/article/abs/pii/037567429190002C)

Mesure au piège que les concentrations anomales d'or ne transitent que
**pendant de brèves périodes**, lorsqu'une crue disloque le pavage de galets.
Hors de ces épisodes, l'or reste immobile sous l'armure du lit.

*Conséquence pour le modèle* : l'hydraulique pertinente est celle de la crue,
non celle du débit moyen. Le modèle raisonne en géométrie et en pente, donc en
conditions morphogènes, ce qui est cohérent — mais il ne sait pas distinguer un
lit pavé d'un lit mobile.

## 3. Distance de transport et évolution des grains

**Knight, J.B., Morison, S.R. & Mortensen, J.K. (1999)** — *The relationship
between placer gold particle shape, rimming, and distance of fluvial transport,
Klondike District, Yukon*, Economic Geology 94(5), 635.
[Notice](https://pubs.geoscienceworld.org/segweb/economicgeology/article-abstract/94/5/635/21885/The-relationship-between-placer-gold-particle)

Relation nette entre forme du grain et distance à la source : arrondi et
aplatissement croissent **rapidement dans les cinq premiers kilomètres**, puis
plus lentement et linéairement au-delà. Le martelage aplatit, l'abrasion
n'affecte guère que l'état de surface.

**Perte de masse par transport** : de l'ordre de **0,01 à 0,1 % par kilomètre**,
selon la granulométrie et l'énergie.

*Conséquence pour le modèle — la plus importante de cette revue.* Si l'or perd
0,05 % de sa masse par kilomètre, il est **pratiquement indestructible** à
l'échelle d'un bassin versant. La chute de teneur vers l'aval ne vient donc pas
de sa disparition, mais de sa **dilution** dans un volume croissant de sédiment
stérile. Modéliser cette chute par une décroissance exponentielle en distance,
comme le faisait la première version, revenait à décrire la mauvaise physique.

Le critère `upstream_source` applique désormais une atténuation fondée sur le
**rapport des bassins drainés** entre le point d'apport et le tronçon étudié,
la distance ne conservant qu'un rôle secondaire (portée allongée à 25 km).
Voir `scoring.exposant_dilution` dans la configuration.

**Ore Geology Reviews (2020)** — *Morphological and compositional analysis of
alluvial gold: the Fresnedoso gold placer (Spain)*.
[Notice](https://www.sciencedirect.com/science/article/abs/pii/S0169136820300184)

Cas d'étude ibérique, contexte hercynien proche de celui du Massif central.

## 4. Dilution et analyse par bassin versant

**Hawkes, H.E. (1976)** — équation de correction de dilution, standard de la
géochimie d'exploration :

```
Cm·Am = Aa(Ca − Cb) + Cb·Am        d'où        Cm − Cb = (Aa / Am)·(Ca − Cb)
```

où `Cm` est la teneur mesurée au point de prélèvement, `Am` la surface du
bassin drainé en ce point, `Aa` la surface de la source anomale, `Ca` sa
teneur, `Cb` le fond géochimique. **L'anomalie au-dessus du fond est donc
proportionnelle au rapport des surfaces drainées** — la dilution est linéaire
en surface.

Des travaux ultérieurs ont montré que l'équation de Hawkes est un cas
particulier d'une famille plus large, introduisant **des coefficients rendant
compte du comportement contrasté des différents éléments** et de la position de
l'anomalie dans le bassin.

*Conséquence pour le modèle* : la fonction `dilution()` reprend exactement la
structure de Hawkes. L'exposant vaut 1 pour la dilution stricte ; la valeur
retenue par défaut (0,5) l'amortit, au titre du « comportement contrasté »
reconnu par cette littérature — l'or est une charge de fond dense qui retarde
sur le sédiment léger et se concentre dans le lit au lieu de se mélanger comme
un traceur passif. **Cet amortissement reste sans mesure à l'appui** : il est
exposé en configuration (`scoring.exposant_dilution`) précisément pour être
discuté.

*Domaine de validité de l'équation* : Hawkes dilue une anomalie **ponctuelle**
dans le sédiment stérile qui l'entoure. Le terme `Aa/Am` n'a de sens que si
l'anomalie occupe une fraction connue et petite du bassin. Une **lithologie**
n'est pas ponctuelle : quand tout le bassin amont est granitique, il n'existe
pas de stérile où se diluer, et le rapport des surfaces ne mesure plus rien.
Le modèle ne dilue donc que les indices ponctuels — gîtes et anciennes mines —
et laisse les classes lithologiques à leur poids plein
(`criteria.CLASSES_ETENDUES`). La version précédente les diluait comme des
filons, ce qui écrasait mécaniquement tout indice lithologique dès que le cours
d'eau grandissait, c'est-à-dire précisément là où l'orpaillage se pratique.

Raffinements publiés, non implémentés : incorporation de la **densité de
drainage**
([GEEA 17-3](https://geea.lyellcollection.org/content/17/3/194)), de la
**pente et du rapport de relief**
([Journal of African Earth Sciences](https://www.sciencedirect.com/science/article/abs/pii/S1464343X16302187)),
et de l'**ordre de Strahler** comme substitut de surface de bassin
([GEEA 4-4](https://pubs.geoscienceworld.org/gsl/geea/article-abstract/4/4/341/22606/Usefulness-of-stream-order-to-detect-stream)).

**Geochemistry: Exploration, Environment, Analysis (2023)** — *Stream sediment
geochemistry in mineral exploration: a review*.
[Notice](https://pubs.geoscienceworld.org/gsl/geea/article/23/4/geochem2022-039/624132/Stream-sediment-geochemistry-in-mineral)

Rappelle qu'un sédiment de ruisseau **représente l'ensemble du bassin amont**,
et non une source ponctuelle comme le ferait un échantillon de sol. C'est
exactement la logique du critère `upstream_source`, qui remonte le graphe
plutôt que de regarder le voisinage du tronçon.

Les traînées de dispersion des éléments traceurs — l'arsenic pour les
minéralisations aurifères épithermales — s'étendent sur **au moins 2 km en
aval** de la source.

## 5. Cartographie de prospectivité

**Zhang, N. & Zhou, K. (2015)** — *Mineral prospectivity mapping with weights of
evidence and fuzzy logic methods*, Journal of Intelligent & Fuzzy Systems.
[Notice](https://journals.sagepub.com/doi/10.3233/IFS-151967)

**Journal of Applied Geophysics (2022)** — *Gold prospectivity mapping and
exploration targeting in the Hutti-Maski schist belt, India: synergistic
application of Weights-of-Evidence, Fuzzy Logic and hybrid models*.
[Notice](https://www.sciencedirect.com/science/article/abs/pii/S0375674222000218)

Ces travaux distinguent les approches **pilotées par la donnée**
(weights-of-evidence, bayésien, réseaux de neurones), qui exigent un corpus de
gisements connus pour l'apprentissage, et les approches **pilotées par la
connaissance** (logique floue), qui encodent un modèle de gisement explicite.

*Conséquence pour le modèle* : l'outil relève de la seconde famille, faute d'un
corpus d'entraînement de placers exploités. Le passage d'une somme pondérée à
un **produit disponibilité × piégeage** correspond à un opérateur *fuzzy AND*,
usuel dans cette littérature pour représenter des conditions conjointes — là où
la somme représente des conditions substituables. La structure retenue n'est
donc pas une invention : c'est la forme canonique pour un facteur
conditionnant.

Une piste ouverte : les couches BRGM `GITES_PT` et `MINES_PT` fournissent un
corpus de gisements connus. Une validation *weights-of-evidence* des poids
actuels devient envisageable, en vérifiant que les tronçons bien notés
coïncident avec les placiers historiquement exploités.

## 6. Contexte français

**BRGM — RP-61745-FR**, *Réévaluation du potentiel français en ressources
minérales*. [PDF](https://infoterre.brgm.fr/rapports/RP-61745-FR.pdf)

**BRGM — RP-57006-FR**, *Catalogue succinct des archives de l'Inventaire minier
de l'Armorique*. [PDF](http://infoterre.brgm.fr/rapports/RP-57006-FR.pdf)

L'Inventaire minier du BRGM s'est réorienté vers l'or à partir des années 1980.
Le Limousin porte surtout des gisements primaires, les placers se concentrant
sur ses marges périgourdines — l'Isle et la Vézère, qui drainent le Massif
central, étant les cours d'eau alluvionnaires les mieux documentés.

---

## 7. Télédétection

La littérature archéologique documente la détection par **LiDAR aéroporté** de
reliefs anthropiques sous couvert forestier, avec une précision décimétrique :
terrasses, remblais, fosses, systèmes parcellaires anciens. Plusieurs travaux
portent explicitement sur les reliques d'exploitations minières historiques.

*Piste pour le modèle* : les anciens chantiers d'orpaillage — souvent
gallo-romains en Limousin — laissent des signatures de ce type. Un secteur déjà
travaillé par les anciens confirme directement qu'il y avait de l'or à
extraire. Le programme **IGN LiDAR HD**, en licence ouverte, couvre environ
80 % du territoire fin 2025. Voir [DONNEES.md](DONNEES.md).

## Ce que la littérature n'a pas validé

Trois choix du modèle restent **empiriques et non sourcés** :

- le rapport rayon de courbure / largeur optimal (2,5) pour le développement
  d'un banc de convexité ;
- le rapport largeur de fond de vallée / largeur du lit optimal (8) pour
  l'encaissement ;
- l'exposant de dilution (0,5). La dilution stricte de Hawkes (exposant 1) est
  elle bien établie ; c'est l'amortissement propre à l'or qui ne repose sur
  aucune mesure publiée retrouvée ici, seulement sur un raisonnement
  qualitatif quant au comportement de la charge de fond dense.

Ils sont isolés en constantes nommées, en tête de leurs modules respectifs,
pour être révisés sans toucher à la logique.
