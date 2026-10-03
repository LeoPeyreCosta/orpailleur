# Orpailleur

Outil de **ciblage des tronçons de cours d'eau propices aux dépôts d'or
alluvionnaire**, pour la France métropolitaine.

Le principe tient en une phrase : *la géomorphologie dit **où** l'or se dépose,
la géologie dit **s'il y a** quelque chose à déposer.* L'outil croise les deux
sur l'ensemble d'un réseau hydrographique, découpe les cours d'eau en tronçons
de quelques centaines de mètres, et attribue à chacun un score explicable.

Il ne prédit pas de l'or. Il classe des tronçons par vraisemblance
géomorphologique et géologique, pour concentrer le temps de terrain là où la
physique du transport sédimentaire est favorable.

---

## Quatre verbes

```
PRÉPARER   la veille, sur l'ordinateur     carte web « Lancer l'analyse »  ou  ./orp analyser
    ↓
EMPORTER   un fichier léger                ./orp emporter → front/terrain/zones/<nom>.json
    ↓                                      AirDrop → Fichiers (iPhone) → bloc « Zone » de l'application
TERRAIN    dans la rivière, hors ligne     lire ce que le terrain dit · tester (3 bâtées) · noter
    ↓
VALIDER    au retour                       relevés CSV · ./orp reponderer · ./orp valider-terrain
```

La carte de bureau sert à **préparer** : choisir une emprise, lancer l'analyse,
comparer les photos aériennes de 1950 et d'aujourd'hui. L'application de
terrain (`front/terrain/`) est **le produit** : une page autonome, hors ligne,
qui ne calcule rien et n'appelle aucun serveur. Elle ne montre pas un score
mais ce que chaque critère **encode**, dit en clair et vérifiable à l'œil — où
la rivière perd son énergie, donc où les lourds s'arrêtent, donc où creuser —
et le **rang** du tronçon parmi ceux de sa rivière. Le pourquoi est au
paragraphe *Ce que la validation établit*, plus bas.

### La veille au soir, en dix minutes

1. **Préparer.** Si l'emprise a déjà été analysée, rien à faire : les fichiers
   sont dans `front/data/` (les fenêtres de `valider-terrain` dans
   `front/data/terrain/`). Sinon, carte de bureau → « Aller à un lieu » →
   tracer le rectangle → « Lancer l'analyse » (cinq à dix minutes).
2. **Emporter.** Une analyse, ou plusieurs fenêtres voisines fusionnées :
   ```bash
   ./orp emporter --entree front/data/terrain/terrain-02.geojson \
                  --entree front/data/terrain/terrain-03.geojson \
                  --nom "Gardons"
   ```
   Le fichier `front/terrain/zones/gardons.json` est écrit, avec le compte de
   tronçons et le poids avant/après. Les tronçons en double entre deux fenêtres
   sont fusionnés ; un affluent qui croise la rivière ne l'est pas. Depuis la
   carte de bureau, le bouton **Emporter sur le téléphone** fait la même chose
   pour l'analyse affichée.
3. **Envoyer.** AirDrop du `.json` vers l'iPhone → « Enregistrer dans
   Fichiers ».
4. **Charger.** Ouvrir l'application à son adresse publiée (voir *Héberger*
   ci-dessous), l'ajouter à l'écran d'accueil, bloc « Zone » → choisir le
   fichier. Il est conservé hors ligne dans l'appareil (IndexedDB), les relevés
   aussi.
5. **Répéter sur le canapé.** « Je ne capte pas : choisir le tronçon » → la
   rivière → un tronçon → lire les déductions et les candidats. Si ça marche
   là, ça marchera dans la rivière.

### Héberger l'application (une fois)

Le GPS d'un téléphone n'est donné qu'aux pages **https** : depuis
`http://192.168.x.x:8080`, la position est refusée sans même demander. Le
workflow `.github/workflows/pages.yml` publie le seul dossier `front/terrain/`
sur GitHub Pages à chaque poussée — jamais les zones ni les relevés, qui
restent sur l'ordinateur et dans le téléphone. L'adresse est alors
`https://zapatox.github.io/BQ/`.

Trois conditions, dans les réglages du dépôt. Le workflow ne peut pas les
remplir lui-même : son jeton n'a pas le droit de créer le site Pages.

- **Pages → Build and deployment → Source : « GitHub Actions ».** Sans elle,
  le workflow échoue à l'étape *configure-pages* sur « Resource not accessible
  by integration ».
- **Environments → github-pages → Deployment branches and tags** : ajouter la
  branche de travail. Par défaut, seule la branche principale (`master`) peut
  déployer ; sans cette règle, l'étape *deploy-pages* refuse la branche.
  Fusionner la branche dans `master` dispense de cette règle.
- **Un dépôt privé n'a droit à Pages qu'avec un compte GitHub Pro.** Avec un
  compte gratuit, deux issues : passer le dépôt en public (*Settings → General
  → Danger Zone → Change visibility* ; il ne contient que du code et des
  sources ouvertes, les analyses et les zones sont ignorées par git), ou
  publier `front/terrain/` dans un second dépôt public dédié.

Les réglages faits, relancer le workflow : onglet *Actions* → « Publier
l'application de terrain » → *Run workflow*.

Sans hébergement https, l'application s'ouvre depuis un serveur local en mode
manuel (« Je ne capte pas »), mais sans GPS et **sans hors-ligne** : les
navigateurs réservent aussi le service worker aux pages https.

---

## Ce que fait l'outil

1. **Récupère** le réseau hydrographique (BD TOPO de l'IGN, repli OpenStreetMap).
2. **Oriente l'écoulement** à partir du MNT RGE ALTI, et non d'un attribut
   déclaratif — sans amont/aval fiable, aucun autre critère n'a de sens.
3. **Reconstitue des brins continus** en suivant, à chaque confluence, le
   contributeur dominant, puis les découpe en tronçons analysables.
4. **Calcule un profil en long** par brin, corrigé du bruit du MNT et des
   contre-pentes aberrantes.
5. **Note onze critères** indépendants, chacun dans `[0, 1]`.
6. **Agrège** en un score pondéré, et **exporte** un GeoJSON que la carte web
   affiche, filtre et re-pondère en direct.

### La structure du modèle

Le score n'est pas une somme de critères. Les critères répondent à deux
questions distinctes, dont l'une conditionne l'autre :

```
score  =  piégeage  ×  ( 0,12 + 0,88 × disponibilité )
```

- **Disponibilité** — *de l'or peut-il arriver ici ?* Source primaire dans le
  bassin amont, proximité d'un accident tectonique.
- **Piégeage** — *s'en dépose-t-il ici ?* Tous les critères géomorphologiques,
  plus la nature du lit.

Les critères de **piégeage** sont agrégés par une **moyenne de puissance**
(exposant 3), non par une moyenne arithmétique. Ils sont *substituables* : un
méandre piège l'or, **ou** une rupture de pente, **ou** une confluence, **ou**
un resserrement de vallée — ce sont des voies alternatives vers le même
résultat physique. Les moyenner revenait à exiger qu'un tronçon soit bon sur
les huit à la fois, ce qu'aucun tronçon réel n'est.

Le produit entre les deux facteurs traduit une dépendance réelle : le plus beau piège du monde ne
retient rien si rien ne passe. Une somme autoriserait la compensation — dans la
version additive, un tronçon sans aucune source amont marquait 0,66, au-dessus
du seuil de cible : le modèle recommandait de prospecter un endroit qu'il
savait stérile, parce que la forme du lit y était belle.

Le plancher de 0,12 n'est pas nul à dessein : l'inventaire des gîtes est
incomplet, et l'absence d'indice recensé n'est pas une preuve d'absence de
minéralisation. Quand la géologie n'a pas pu être consultée du tout, la
disponibilité vaut 0,55 — ni crédit ni pénalité — et le champ `confiance` le
signale.

### Les onze critères

| Critère | Question de terrain | Poids par défaut |
|---|---|---|
| `slope_break` | Le bief passe-t-il d'une pente raide à une pente calme ? | 0,20 |
| `meander_inner_bend` | Le tracé forme-t-il un virage propice à un banc de convexité ? | 0,18 |
| `upstream_source` | Le bassin amont draine-t-il un gîte, une ancienne mine, ou une formation favorable ? | 0,15 |
| `stream_power_drop` | La puissance spécifique chute-t-elle vers l'aval ? | 0,12 |
| `confluence` | Le tronçon est-il juste en aval d'une confluence qui compte ? | 0,12 |
| `width_expansion` | Le lit s'élargit-il après un étranglement ? | 0,08 |
| `placer_host` | Le lit repose-t-il sur des alluvions, proches du substratum ? | 0,06 |
| `low_gradient` | La pente locale est-elle plus faible que le régime propre à ce cours d'eau ? | 0,05 |
| `fault_proximity` | Un accident tectonique — donc un filon possible — passe-t-il à proximité ? | 0,04 |
| `confinement` | La vallée est-elle assez encaissée pour que les alluvions restent minces ? | 0,10 |

### L'arsenic, seule mesure du modèle

Tous les autres indices de disponibilité sont **déduits** : une lithologie rend
un filon plausible, un gîte recensé le rend certain quelque part en amont. Or
l'inventaire BRGM recense ce que l'industrie a jugé exploitable **en roche** —
vingt gîtes aurifères sur le district filonien de Saint-Yrieix, un seul sur le
Salat, zéro sur le Gardon d'Anduze, alors que ce sont les deux dernières qu'on
orpaille. Aucun réglage de poids ne corrige cela : le défaut est dans la donnée
d'entrée.

Une teneur relevée dans le sédiment du lit ne dit pas ce qu'on a cherché : elle
dit ce qu'il y a. L'or n'est pas analysé en routine, l'arsenic l'est — et
l'arsénopyrite accompagne l'or dans les filons hercyniens.

Trois choix méritent d'être connus :

- **Le sédiment, jamais l'eau.** L'arsenic dissous dépend du pH, du débit et de
  la saison. Celui du sédiment est la signature du bassin qui l'a produit.
- **Une anomalie est relative, pas absolue.** Un seuil en mg/kg dépendrait de
  la roche encaissante, de la granulométrie et du protocole d'extraction. Le
  modèle normalise sur le **fond régional** — la médiane des stations de
  l'emprise — et sature à dix fois ce fond. Les teneurs géochimiques étant
  log-normales, c'est le rapport qui fait sens, non l'écart.
- **Le fond se lit sur l'emprise de contexte, pas sur celle du réseau.** Une
  analyse ne sert au *rattachement* qu'à trois cents mètres d'un tronçon, mais
  le fond est régional par définition, et une médiane sur trois stations est un
  tirage, pas une statistique. En dessous de dix stations le modèle renonce à
  parler de fond et laisse le critère inconnu : un fond effondré rendrait
  anomal tout sédiment ordinaire, et le critère fabriquerait des cibles au lieu
  d'en trouver.
- **Une station renseigne l'amont autant que l'aval.** Ce qu'elle mesure a été
  érodé quelque part en amont : une teneur anormale y désigne son bassin comme
  porteur. Et le même matériau continue vers l'aval en se diluant. Les stations
  étant clairsemées — une dizaine sur une emprise de travail — s'en tenir à
  l'amont laisserait le critère muet presque partout.

**Le critère ne porte que des preuves positives.** Il est absent dans deux cas,
et jamais nul : quand rien n'a été prélevé dans le bassin regardé, et quand ce
qui a été prélevé est au fond régional. Les deux tiennent à la même raison.
L'arsenic *trace* l'or, il ne l'est pas : une anomalie franche désigne une
minéralisation en amont, mais une teneur de fond n'exclut rien — l'or existe
sans arsenic, une station représente tout un sous-bassin, et la teneur d'un
sédiment dépend de la granulométrie et du protocole autant que de la roche.

Laisser une mesure de fond compter pour zéro revenait à ce que le silence d'un
indice indirect annule un gîte aurifère recensé. Sur le contrôle, le Salat
perdait ainsi les deux tiers de ses cibles. Une note retenue s'étale donc de
0,5 — anomalie à peine marquée, ni crédit ni pénalité — à 1,0 pour une anomalie
franche.

### La hiérarchie des indices amont

Le critère `upstream_source` ne se contente pas de lire la lithologie. Il
classe les indices par force de preuve :

| Indice en amont | Poids | Pourquoi |
|---|---|---|
| Ancienne mine aurifère | 1,00 | minéralisée, assez riche pour être exploitée, et affleurante — donc érodée |
| Gîte aurifère recensé | 0,95 | minéralisation constatée, pas seulement plausible |
| Lithologie forte (filon, cisaillement, sulfures) | 0,80 | filon plausible, non constaté |
| Occurrence non aurifère | 0,40-0,50 | district métallifère : plusieurs substances s'associent souvent |
| Lithologie modérée (socle cristallin ou métamorphique) | 0,45 | encaissant favorable, indice indirect |
| Matériau de placer | 0,15 | alluvions : un piège, pas une source |

Chaque contribution décroît avec la distance amont : une mine d'or à 30 km pèse
moins qu'une lithologie favorable à 1 km, parce que l'or se disperse et
s'affine en descendant.

Les mêmes indices lus sur la carte régionale **au-delà du réseau acquis**
(« amont régional » dans la fiche d'une cible) portent le même poids, **décoté
de 45 %** (`criteria.CREDIT_CONTEXTE`) : la direction d'arrivée d'un cours
d'eau dit de quel socle il descend, mais pas quelle part de son bassin ce
socle représente.

**Deux atténuations, deux domaines.** La distance s'applique à tous les
indices. La **dilution** de Hawkes, elle, ne s'applique qu'aux indices
*ponctuels* — gîtes et mines : un filon livre une quantité fixe d'or, qui se
répartit dans un volume croissant. Une lithologie couvre une surface ; quand
tout le bassin amont est granitique, il n'y a pas de stérile où se diluer, et
le rapport des surfaces drainées ne mesure plus rien.

#### Pourquoi l'encaissement de la vallée

L'or se dépose au contact du substratum. Ce qui rend un tronçon exploitable
n'est donc pas seulement la qualité du piège, mais l'épaisseur de matériau
au-dessus de ce contact : trente centimètres de graviers sur bedrock se
travaillent, dix mètres de remplissage non.

Cette épaisseur ne se mesure pas depuis un MNT, mais la largeur du fond de
vallée la trahit. L'outil sonde donc une section en travers de part et d'autre
du lit et cherche à quelle distance le terrain se relève. L'optimum n'est pas
au plus étroit : une gorge évacue tout et n'offre que des marmites, une plaine
alluviale enfouit. Entre les deux, la vallée qui alterne resserrements et
petits élargissements est la configuration classique des placiers exploitables.

Le seuil qui marque la sortie du fond de vallée suit la taille du cours d'eau —
cinq mètres au-dessus du lit sont négligeables dans la vallée de l'Hérault et
hors d'atteinte au bord d'un ruisseau.

Chaque tronçon exporté porte **ses dix sous-scores séparément**. Le score
global n'est jamais une boîte noire : la carte affiche la contribution de
chaque critère, et les curseurs permettent de rejouer la pondération
instantanément, sans relancer l'analyse.

---

## Démarrage le plus simple

**Double-cliquez `Lancer Orpailleur.command`** (macOS, Linux) ou
**`Lancer Orpailleur.bat`** (Windows).

Le premier lancement installe l'environnement Python et les dépendances Node —
comptez une à deux minutes — puis ouvre la carte dans le navigateur. Les fois
suivantes, le démarrage est immédiat. Laissez la fenêtre du terminal ouverte
tant que vous utilisez la carte ; la fermer arrête le serveur.

## Installation manuelle

```bash
# Moteur d'analyse (Python 3.9+)
pip install -r requirements.txt

# Carte web (Node 16+)
npm install
```

Aucune dépendance à GDAL : l'altimétrie passe par le service de calcul de la
Géoplateforme plutôt que par le téléchargement de dalles de MNT, ce qui évite
plusieurs gigaoctets et une installation pénible sous Windows.

## Utilisation

### Depuis la carte (le plus simple)

```bash
npm start        # puis http://localhost:8080
```

**Sélectionner une zone sur la carte**, tracer un rectangle au glisser, puis
**Lancer l'analyse**. L'avancement s'affiche en direct et le résultat se charge
tout seul à la fin. L'emprise est limitée à 0,35° de côté (~27 km) : au-delà
l'analyse dure des dizaines de minutes et sature le service altimétrique.

### Les analyses enregistrées

Chaque analyse lancée depuis la carte écrit un fichier dans `front/data/`, et
le menu **Analyses enregistrées** permet d'y revenir sans rien recalculer — ce
qui compte, puisqu'une analyse coûte plusieurs minutes d'appels réseau.

Elles ne sont plus étiquetées par leur nom de fichier : `zone-2026-09-19T14-05-33.geojson`
est une date illisible et ne dit pas où. Le menu affiche la date, le nombre de
tronçons et le nombre de cibles, lus dans les métadonnées du fichier.

Et elles se suppriment depuis l'interface. Sans cela chaque analyse laissait
plusieurs mégaoctets pour toujours, et la liste devenait inutilisable au bout
de quelques semaines. Le jeu de démonstration est protégé : il est versionné et
sert de repli quand le dossier est vide.

### Le millésime des fonds photographiques

Un bandeau sous la carte donne la période du fond affiché, et les deux périodes
côte à côte quand le comparateur est actif — c'est l'information décisive quand
on cherche un paléo-chenal : *de quand date ce que je regarde ?*

Les fonds historiques ont une période nette (1950-1965, 1820-1866). La **photo
aérienne actuelle n'en a pas** : c'est une mosaïque de campagnes
départementales, et l'année change d'un département à l'autre à l'intérieur de
la même couche. Le bandeau affiche donc « millésimes variés » et renvoie au
[tableau officiel des dates de prise de vue](https://data.geopf.fr/annexes/ressources/fiches/photographies-aeriennes-RVB/geoportail_dates_des_prises_de_vues_aeriennes-RVB.pdf),
qui donne le détail par département.

Mieux serait d'afficher l'année tuile par tuile, ce qui suppose que l'IGN
publie soit une dimension temporelle sur la couche, soit une couche de dates
interrogeable. **Rien ne dit que ce soit le cas**, et ce projet a déjà payé
pour avoir supposé un identifiant de couche — c'est pourquoi la carte de
Cassini a été retirée. `./orp sonder` vérifie donc les deux mécanismes sur les
capacités WMTS réelles, et le dit noir sur blanc dans la section B.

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

Les hypothèses testées sont consignées dans [`docs/hypotheses.md`](docs/hypotheses.md),
**écrites avant d'être lancées**. Git horodate : une prédiction ajoutée après
coup se voit.

**Attention aux essais répétés.** Chaque pondération essayée est un degré de
liberté dépensé : en tester vingt et retenir la meilleure produit un p autour
de 1/20 par le seul hasard. Le p affiché ne vaut que pour *une* hypothèse posée
d'avance. Notez ce que vous essayez, et divisez votre seuil par le nombre
d'essais. Le rapport le rappelle en pied de page.

### Ce que la validation établit, et ce qu'elle n'établit pas

Trois échelles, trois verdicts différents. Les confondre serait le plus sûr
moyen de se tromper.

| échelle | ce qui la teste | verdict |
|---|---|---|
| **région** — y a-t-il de l'or ici ? | 4 zones de contrôle (`controler`) | **établi** : l'Eure crayeuse plafonne à 0,20, les zones aurifères montent bien plus haut |
| **tronçon dans sa fenêtre** — où sur cette rivière ? | 48 témoins d'orpaillage | **indiscernable de la pente locale seule** |
| **200 m** — quel banc de graviers ? | rien | **non testé** |

La ligne du milieu mérite le détail, parce qu'elle a coûté trois hypothèses
pré-inscrites (voir [`docs/hypotheses.md`](docs/hypotheses.md)).

Le rang médian par cours d'eau est de 0,761 sur 31 cours d'eau — nettement
au-dessus du hasard. Mais **la pente locale seule obtient 0,828**, et opposés
témoin par témoin, le modèle l'emporte sur 13 cours d'eau contre 18 : ni l'un
ni l'autre n'est significatif (p = 0,86 et p = 0,24). Dix critères de plus
n'ajoutent rien de mesurable à cette échelle.

Deux raisons, et aucune n'est un défaut du modèle :

- **les témoins sont tous en pays aurifère.** Aucun n'est en zone stérile, donc
  la disponibilité — la moitié du modèle — n'a aucun contraste à exploiter.
  C'est le contrôle en zones connues qui la teste, et il la valide ;
- **les témoins sont des sites d'orpaillage de loisir**, donc plats et
  accessibles par construction. L'accessibilité seule les classe à 0,744, à
  peine moins que le modèle entier. Le recrutement est confondu avec ce qu'on
  mesure.

Ce jeu de témoins a donc dit tout ce qu'il pouvait dire. Continuer à régler les
poids dessus reviendrait à ajuster du bruit et un biais de recrutement.

### Sur le terrain : l'application de déduction

`front/terrain/` est une page autonome — aucune dépendance, aucun appel
serveur, un service worker pour s'ouvrir sans réseau. Elle enchaîne, dans
l'ordre du geste :

1. **Où je suis** — GPS, ou tronçon choisi à la main quand la gorge coupe le
   signal (liste de l'amont vers l'aval, ou toucher du plan). Les faits en
   clair : largeur du lit, pente **et sa part de la pente d'équilibre du lit**,
   vallée (gorge, équilibrée, plaine), altitude, nature, accès. Le **rang** du
   tronçon parmi ceux de sa rivière et à moins de 2 km. Le score n'apparaît
   que dans un repli « détails ».
2. **Ce que le terrain dit ici** — chaque critère du modèle traduit en
   *constat → conséquence → geste*, aux seuils du modèle. La pente rapportée à
   l'équilibre porte l'étiquette « signal le plus fiable (31 cours d'eau) » ;
   les mécanismes de piégeage (intrados, rupture de pente, chute de puissance,
   élargissement, confluence, encaissement, alluvions sur socle) « à vérifier
   sur place » ; la source amont et l'arsenic « contexte : quelle rivière, pas
   où ». Un lit stagnant ou un bief mort passe en rouge, en tête : *ne pas
   insister*.
3. **Où poser la batée** — le geste prioritaire, une check-list des pièges
   visibles (bedrock et fissures en travers, tête de barre, ombre des blocs,
   argile = faux bedrock, sable noir, pavage) et le **protocole** : trois
   bâtées au meilleur point, creusées jusqu'au bedrock ou à l'argile ; deux
   avec des couleurs → *bon* ; une → une quatrième puis décider ; aucune →
   *rien*, candidat suivant.
4. **Prochains candidats** — les cinq meilleurs tronçons à moins de 2 km, avec
   distance, cap, amont/aval et raison. Toucher = lire sans y être.
5. **Plan** — tronçons touchables, courant surligné, candidats numérotés.
6. **Noter** — une barre fixe en bas : *rien*, *paillettes*, *bon*, puis le
   nombre de bâtées, le piège testé, une note. Chaque relevé fige position et
   précision (ou « manuelle »), tronçon, **rang**, score, **version du code**
   et zone, pour rester interprétable quand le modèle aura changé.

Ce qui manque au projet, ce sont des positions précises avec un résultat, et
**autant de négatifs que de positifs sur la même rivière** : sans endroits où
l'on a lavé sans rien trouver, le piégeage ne peut être ni validé ni calibré.
Personne ne publie ces négatifs — les guides ne recensent que les bons coins.

La zone chargée vient de `./orp emporter` (format `orpailleur-terrain/2`,
tronçons, faits, sous-scores, géométrie au mètre) ou, à défaut, d'un export
complet de `./orp analyser`. Elle vit dans IndexedDB : le stockage local
plafonne vers cinq mégaoctets sur iPhone, et deux fenêtres des Gardons en font
déjà plus. Hébergement et conditions : voir *Quatre verbes* en tête de ce
fichier.

### En ligne de commande

Le lanceur `./orp` trouve l'interpréteur du projet tout seul : ni environnement
virtuel à activer, ni hésitation entre `python` et `python3`.

```bash
# 1. Vérifier que les services distants répondent
./orp verifier-sources --bbox 1.19,45.45,1.21,45.47

# 1 bis. Diagnostic complet dans un fichier (à joindre en cas de problème) :
#        teste chaque service, exécute une analyse réduite, et si un nom de
#        couche WFS est erroné, liste les couches réellement publiées.
./orp diagnostic --sortie diagnostic.txt

# 2. Analyser une emprise (minlon,minlat,maxlon,maxlat en degrés WGS84)
./orp analyser \
    --bbox 1.14,45.44,1.27,45.52 \
    --sortie front/data/saint-yrieix.geojson \
    --rapport front/data/saint-yrieix.txt

# 3. Ouvrir la carte
npm start        # puis http://localhost:8080
```

Options utiles :

| Option | Effet |
|---|---|
| `--longueur-troncon 100` | tronçons plus fins (analyse plus longue) |
| `--sans-geologie` | ignore le BRGM ; les poids restants sont renormalisés |
| `--sans-altimetrie` | analyse rapide, sans aucun critère de pente |
| `--config mon.yml` | pondération et sources personnalisées |
| `-v` | journal détaillé |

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

### Sonder les services

```bash
./orp sonder --sortie sonde.txt
```

Inventorie ce que les services publient réellement — catalogues de couches,
identifiants WMTS, vocabulaire des nomenclatures, API REST — et sous quelle
combinaison de version, d'ordre d'axes et de format ils répondent. Ce que la
documentation annonce s'est révélé faux trois fois sur trois dans ce projet.

### Zones de contrôle

```bash
./orp controler          # les quatre zones, puis un rapport comparatif
```

Quatre emprises documentées pour confronter le modèle à ce qui est connu —
dont une **zone stérile** sur la craie du Bassin parisien, sans laquelle on ne
mesure que sa capacité à dire oui. La commande produit `controle.txt` : les
quatre analyses, leur validation, un tableau comparatif et un verdict. Voir
**[ZONES_TEST.md](ZONES_TEST.md)**.

### Tests

```bash
.venv/bin/python tests/test_regressions.py    # pannes déjà constatées
.venv/bin/python tests/demo_synthetique.py    # chaîne complète hors ligne
```

`test_regressions.py` rejoue les défaillances survenues sur données réelles.
Le banc synthétique ne les avait pas vues, parce qu'il fabriquait des données
trop propres — géométries en deux dimensions, natures toutes identiques,
largeurs constantes. C'est exactement ce que ces cas couvrent.

Sans réseau, un jeu de démonstration synthétique permet de découvrir la carte :

```bash
.venv/bin/python tests/demo_synthetique.py && npm start
```

---

## La carte

- **Fonds IGN** : plan, orthophoto actuelle, et surtout les couches
  historiques — **photos aériennes 1950-1965**, **carte d'état-major
  (1820-1866)**.
- **Comparateur temporel** : une poignée verticale glissante superpose deux
  époques. C'est le meilleur outil de reconnaissance à distance : les
  paléo-chenaux, bras morts et anciens chantiers d'orpaillage sont souvent
  lisibles sur les vues de 1950 et effacés aujourd'hui par l'enrésinement et le
  recalibrage des cours d'eau.
- **Curseurs de pondération** : reclassent tout le réseau en direct.
- **Fiche par tronçon** : score, confiance, **rive à prospecter**, l'indice
  amont *nommé* (« ancienne mine aurifère à 3,2 km — nom_gite=Lauriéras »),
  sinuosité, pentes locale et amont, largeur estimée, chevelu amont, altitude.
- **Gîtes et anciennes mines** en surimpression : cercle pour un gîte, carré
  pour une mine, doré pour l'or. Voir d'où vient la note vaut mieux que la
  déduire.

La mention *rive à prospecter* découle du signe de la courbure : dans un
virage, la charge dense coupe au plus court et se dépose à l'intrados. L'outil
indique donc quelle berge remonter, pas seulement quel tronçon viser.

---

## Configuration

Tout est dans `config/sources.yml` : points d'accès des services, tailles de
fenêtres d'analyse, distances caractéristiques, poids du modèle, et surtout les
**signatures lithologiques** — les motifs recherchés dans les descriptions BRGM
pour classer une formation en source primaire potentielle, en matériau de
placer, ou en terrain défavorable.

Les noms de couches WFS du BRGM évoluent : plusieurs sont essayées dans
l'ordre, et si aucune ne répond, le score géologique est neutralisé plutôt que
de faire échouer l'analyse. `verifier-sources` indique laquelle a été retenue.

## Structure

```
orpailleur/
  sources/      accès BD TOPO, RGE ALTI, géologie BRGM (WFS, API altimétrique)
  geom/         graphe du réseau, chaînage, segmentation, morphométrie, profils
  scoring/      critères élémentaires et agrégation pondérée
  pipeline.py   orchestration complète
  export.py     GeoJSON et rapport ; emporter.py : le fichier léger du téléphone
  rejeu.py      rejouer une pondération sans réseau ; terrain.py, temoins.py : validation
  cli.py        ligne de commande
config/         configuration, signatures lithologiques, témoins d'orpaillage
front/          carte Leaflet de préparation (Leaflet servi en local)
front/terrain/  application de terrain, publiée seule sur GitHub Pages
server/         serveur Express : fichiers statiques, analyses, emporter
tests/          non-régression et banc d'essai synthétique hors ligne
docs/           hypothèses pré-inscrites et leurs verdicts
```

## Limites à connaître

- Le réseau hydrographique est acquis sur une emprise **élargie de 6 km**
  (`segmentation.marge_amont_m`), parce que la source primaire d'un tronçon est
  presque toujours en amont, donc hors de la fenêtre demandée. Seuls les
  tronçons de la fenêtre sont scorés et exportés.
- La géologie et les gîtes, eux, sont pris **beaucoup plus large**
  (`segmentation.marge_contexte_m`, 30 km par défaut) : ce sont des couches
  légères, là où le réseau coûte cher. Une tête de réseau posée sur le bord de
  l'emprise acquise n'est pas une source mais une **coupure** — le point où un
  bassin qu'on n'a pas acquis se déverse dans le réseau connu. Le modèle lui
  attribue la géologie du terrain qui l'alimente, avec une décote, et la nomme
  « amont régional » dans la fiche des cibles. Ce terrain est le **bassin
  versant topographique** de la BD TOPO, dont on retranche la fenêtre déjà lue
  arête par arête ; à défaut — service muet, ou tête posée hors de tout
  polygone — on retombe sur un demi-disque amont
  (`segmentation.rayon_contexte_m`), plus grossier mais orienté dans la bonne
  direction. Sans cela, le Salat — qui entre
  dans n'importe quelle fenêtre en drainant déjà des centaines de km² de socle
  pyrénéen — était jugé sur les six derniers kilomètres de son bassin, donc
  déclaré stérile faute d'avoir été regardé. Ces bassins sont à l'échelle de la
  zone hydrographique BD Carthage — quelques polygones sur une emprise de
  travail : trop grossier pour donner un bassin par tronçon, ce que le modèle
  continue d'estimer par la loi de Hack, mais exactement la bonne échelle pour
  une tête de réseau coupée.
- La largeur du lit est **mesurée** sur le polygone de `surface_hydrographique`
  quand il en existe un, et estimée par `classe_de_largeur` sinon. Elle n'est
  jamais mesurée sur un plan d'eau : le polygone d'un étang est celui de
  l'étang, pas du ruisseau qui le traverse, et la largeur alimente quatre
  critères à la fois. Le tronçon garde donc son estimation, et reste par
  ailleurs pénalisé comme lit stagnant.
- Les critères de pente sont **neutres à l'échelle** : un fleuve et un ruisseau
  sont jugés chacun à son propre régime. `slope_break` note la chute *relative*
  de pente, sans bonus de raideur absolue ; `low_gradient` compare la pente
  locale à celle qu'appelle la largeur du lit (un ruisseau de 2 m coule à 3 %,
  un fleuve de 35 m à 0,2 %). La commande `analyser` affiche une répartition
  du score par classe de largeur : si une classe s'effondre, c'est la
  calibration qu'il faut interroger, pas la rivière.
- **L'inventaire BRGM recense des gisements, pas des placers.** Le contrôle sur
  zones connues l'a montré nettement : 1 gîte aurifère sur 14 sur le Salat,
  première rivière aurifère de l'Ariège ; 0 sur 24 sur le Gardon d'Anduze,
  rivière d'orpaillage. Le critère `upstream_source` est donc structurellement
  affamé là où l'or est justement alluvionnaire, et le modèle favorise les
  districts filoniens. C'est la limite la plus sérieuse de l'outil aujourd'hui,
  et elle ne se corrige pas par un réglage de poids : il y faudrait une source
  de données que le BRGM ne diffuse pas en WFS.
- Le score est **absolu**, pas relatif à l'emprise : une zone médiocre ne
  produit pas de bonnes cibles par simple effet de classement.
- La largeur du lit est **mesurée** sur le polygone de surface en eau de la
  BD TOPO quand il existe, et estimée par une relation empirique sinon — les
  petits écoulements n'y figurent qu'en ligne. La fiche indique lequel des deux
  s'applique. Quatre critères en dépendent (`meander_inner_bend`,
  `width_expansion`, `low_gradient`, `confinement`), d'où l'intérêt de la
  mesure là où elle est possible.
- Un tronçon noyé dans une **retenue** ou un étang est disqualifié, non
  pénalisé à la marge : son score est réduit d'un facteur 0,15 quelles que
  soient ses qualités géométriques. L'eau y stagne, les fines recouvrent le
  fond, et l'or se retrouve sous des mètres de vase.
- L'**accessibilité** (distance à la voie la plus proche) est un attribut, pas
  un critère : elle ne dit rien de la présence d'or, seulement de l'effort pour
  aller voir. Une bonne cible au fond d'un vallon reste une bonne cible.
- La géologie harmonisée du BRGM au 1/50 000 ne couvre pas uniformément le
  territoire ; à défaut, la carte au 1/1 000 000 est bien plus grossière.
- L'outil ignore totalement le volet réglementaire. La prospection en cours
  d'eau relève du code minier et d'arrêtés préfectoraux, et l'autorisation du
  propriétaire riverain est requise : cette vérification reste entièrement à la
  charge de l'utilisateur.

## Fondements scientifiques

Le modèle a été confronté à la littérature publiée : voir
**[REFERENCES.md](REFERENCES.md)**, qui cite les travaux et dit ce que chacun a
changé dans le code. En résumé :

- la chute de teneur vers l'aval est portée par la **dilution** dans le
  sédiment stérile, non par une décroissance en distance — l'or perd 0,01 à
  0,1 % de sa masse par kilomètre, donc il ne disparaît pas, il se répartit ;
- la structure **disponibilité × piégeage** correspond à un opérateur *fuzzy
  AND*, forme canonique d'un facteur conditionnant dans la littérature de
  cartographie de prospectivité ;
- la concentration opère à l'échelle du **banc (10-100 m)** et du **bief
  (>1000 m)**, ce qui encadre le choix de segmentation ;
- l'atténuation reprend la structure de l'**équation de Hawkes (1976)**,
  standard de la géochimie d'exploration.

Le registre des données — exploitées, repérées, écartées, avec le motif dans
chaque cas — est dans **[DONNEES.md](DONNEES.md)**. La commande
`orpailleur sonder` teste les pistes non encore exploitées.

## Sources de données

- **IGN — Géoplateforme** : BD TOPO (hydrographie), RGE ALTI (altimétrie),
  orthophotos actuelles et historiques, carte d'état-major.
- **BRGM — geoservices** : lithologie, objets structuraux, et surtout les
  **gîtes minéraux** (`GITES_PT`, `GITES_EMP`) et **anciennes mines**
  (`MINES_PT`, `MINES_EMP`). Ce service tourne sous MapServer et ne sert pas de
  JSON : le client bascule automatiquement en GML.
- **OpenStreetMap** : repli hydrographique hors couverture BD TOPO.
