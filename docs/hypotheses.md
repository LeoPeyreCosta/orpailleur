# Journal des hypothèses

Ce fichier existe pour une seule raison : **empêcher de se mentir à soi-même.**

Régler le modèle sur les quarante-huit témoins, puis annoncer le progrès mesuré
sur ces mêmes quarante-huit témoins, vide le résultat de son sens. Vingt
pondérations essayées produisent un p autour de 1/20 par le seul hasard, et
rien dans le rapport ne le signalera : il affichera un beau chiffre.

La parade n'est pas technique, elle est comptable. **On écrit ce qu'on va
chercher avant de le chercher**, on note combien d'essais on a dépensés, et on
garde la trace des hypothèses réfutées aussi soigneusement que des autres. Git
horodate chaque entrée : une prédiction ajoutée après coup se voit.

## Règles

1. Une hypothèse s'écrit **avant** de lancer la commande, avec sa prédiction et
   ce qui la réfuterait. Une prédiction qu'aucun résultat ne peut contredire
   n'est pas une hypothèse.
2. Le résultat s'ajoute **sous** l'entrée, sans jamais la réécrire.
3. Les essais se comptent. Après *n* essais, le seuil n'est plus 0,05 mais
   0,05 / *n*.
4. Une hypothèse réfutée reste dans le fichier. C'est même le plus utile :
   elle dit où ne pas retourner.

## Ce que les témoins actuels peuvent juger

Ils ne jugent **pas** un spot, ils jugent une rivière. Un témoin est rattaché
au tronçon du cours d'eau nommé le plus proche, dans un rayon de huit
kilomètres autour du centre de la commune ; sa précision est celle de la
rivière, pas du banc de graviers.

Or le classement *entre* rivières est porté par la **disponibilité**, parce
qu'entre deux tronçons voisins elle ne varie pas : la portée de l'indice amont
est de 25 km, les stations d'arsenic sont espacées de dizaines de kilomètres.
Le classement *à l'intérieur* d'une rivière est du **piégeage** pur, soit 0,81
de poids sur 0,87 tirés de la seule géométrie du MNT.

**Conséquence : les témoins peuvent départager les trois critères de
disponibilité, et eux seuls.** Un delta d'ablation proche de zéro sur un
critère de piégeage ne le disculpe ni ne l'accuse — il dit que ce test ne le
voit pas. Le piégeage attend des relevés de terrain avec leurs négatifs.

> **Correction du 18/09/2026, après H1.** Ce paragraphe est faux, et l'ablation
> l'a montré : les deux plus gros deltas sont des critères de *piégeage*
> (`low_gradient` −0,075, `slope_break` +0,023), loin devant les trois de
> disponibilité. Le raisonnement oubliait une étape. Le rang d'un témoin est sa
> position **à l'intérieur de sa fenêtre** — or à l'intérieur d'une fenêtre, la
> disponibilité ne varie presque pas, et c'est le piégeage qui classe. Les
> témoins testent donc bien le piégeage, mais à l'échelle du **tronçon de
> rivière sur une dizaine de kilomètres**, avec le bruit d'un positionnement à
> la commune — ni la rivière seule, ni le banc de graviers. Ce qui reste hors de
> portée, c'est le choix entre deux tronçons voisins de 200 m.

---

## H1 — L'arsenic mesuré porte-t-il plus de signal que les gîtes déduits ?

**Posée le 18/09/2026, avant tout résultat. Code `6b9a7df`.**

### La question

La disponibilité repose sur trois critères : `upstream_source` (0,12),
`anomalie_geochimique` (0,12) et `fault_proximity` (0,03). Lequel porte
réellement le classement des rivières ?

### Le raisonnement

Le code affirme déjà une asymétrie, sans l'avoir jamais vérifiée :

> `anomalie_geochimique` est le seul de ces trois critères à *mesurer* plutôt
> qu'à déduire : une teneur relevée dans le sédiment du lit ne dit pas ce qu'on
> a cherché, elle dit ce qu'il y a. Les deux autres héritent du biais de
> l'inventaire des gîtes, qui recense les gisements exploités en roche et
> ignore les placers.

Le fait qui donne du poids à cette affirmation : **vingt gîtes aurifères sur le
district filonien de Saint-Yrieix, un seul sur le Salat** — qui est pourtant la
seule rivière de France où l'orpaillage de loisir est autorisé par arrêté. Si
l'inventaire des gîtes voit les filons et manque les placers, il devrait mal
classer précisément les rivières que les orpailleurs fréquentent.

### La prédiction

**Retirer `anomalie_geochimique` dégrade la médiane par cours d'eau davantage
que retirer `upstream_source`.**

Chiffrée, pour qu'elle soit réfutable : delta(arsenic) < delta(source amont),
et delta(arsenic) au moins deux fois plus négatif.

### Ce qui la réfute

- delta(source amont) plus négatif que delta(arsenic) → l'inventaire des gîtes
  porte le signal, et le commentaire du code a tort ;
- les deux deltas proches de zéro → aucun des deux ne porte le classement, et
  le 0,754 vient d'ailleurs — probablement du piégeage, ce qui serait une
  surprise vu ce qui précède, et une piste ;
- les deux deltas fortement négatifs et comparables → les deux indices sont
  redondants, et il n'y a rien à arbitrer.

### La commande

```bash
./orp reponderer --ablation --sortie ablation.txt
```

Une ablation par critère, en quelques secondes, sans appel réseau.

### Essais dépensés

1 (celui-ci). Seuil de significativité applicable : 0,05.

### Résultat — 18/09/2026, code `37be8a9`

```
    critere retire           rivieres  mediane   delta  regions  p region
    (reference)                    28    0.785       —      7/8    0.0352
    low_gradient                   28    0.710  -0.075      8/8    0.0039
    anomalie_geochimique           28    0.771  -0.014      7/8    0.0352
    meander_inner_bend             28    0.780  -0.004      7/8    0.0352
    ...
    confluence                     28    0.795  +0.010      7/8    0.0352
    upstream_source                28    0.795  +0.010      7/8    0.0352
    slope_break                    28    0.808  +0.023      7/8    0.0352
```

**H1 n'est pas confirmée.**

La direction prédite tient : delta(arsenic) = −0,014 est bien inférieur à
delta(source amont) = +0,010, et c'est le seul des deux à être négatif. Mais
c'est la clause de réfutation n° 2 qui s'applique — *« les deux deltas proches
de zéro → aucun des deux ne porte le classement »*. Retirer entièrement
l'arsenic coûte 0,014 de rang médian sur 0,785. Ce n'est rien.

Ce qui survit du raisonnement : retirer `upstream_source` **améliore** le
classement (+0,010). Le biais de l'inventaire des gîtes, invoqué pour motiver
l'hypothèse, semble donc réel — mais l'arsenic ne le compense pas, il est
simplement muet lui aussi. Les deux indices de disponibilité, qui pèsent
ensemble 0,24, ne portent pas le résultat de 0,785.

**Ce que je n'avais pas prévu**, et qui compte davantage : les deux plus gros
deltas sont des critères de *piégeage*. `low_gradient` (poids 0,044) porte cinq
fois plus que n'importe quel autre, et `slope_break` (poids 0,158, le plus
lourd du modèle) **nuit** — le retirer améliore la médiane. Voir la correction
de méthodologie ajoutée plus haut : le raisonnement qui excluait le piégeage de
ce test était faux.

### Réserves, à lire avant d'agir

1. **Onze ablations, donc onze essais.** Le p de 0,0039 devient 0,043 après
   correction de Bonferroni. Il passe encore, de justesse.
2. **Trois témoins manquaient.** Ce passage a tourné avec un défaut du rejeu :
   l'export remplace un nom absent par l'étiquette « cours d'eau sans nom », que
   le rejeu prenait pour un vrai nom, empêchant le repli par la distance.
   `allier`, `oust` et `cere` ont disparu — 28 cours d'eau au lieu de 31.
   Corrigé depuis ; **l'ablation est à relancer** avant de rien conclure.
3. **`low_gradient` est ambigu.** Le retirer baisse la médiane (0,785 → 0,710)
   mais *améliore* le test des signes (7/8 → 8/8). Les deux mesurent des choses
   différentes — effet et significativité — et elles divergent ici. Avec huit
   régions, c'est une seule région qui bascule.

### Essais dépensés

12 au total (11 ablations + la variante de pondération du 18/09 à 08h52, qui
donnait 0,782 contre 0,785 — sans effet). Seuil applicable : 0,05 / 12 ≈ 0,004.

### Reprise après correction — 18/09/2026, code `7bbbcc5`

Les trois témoins manquants sont revenus (31 cours d'eau). **La conclusion ne
change pas, et les deux trouvailles inattendues se renforcent :**

```
    (reference)                    31    0.761       —      7/8    0.0352
    low_gradient                   31    0.664  -0.097      8/8    0.0039
    anomalie_geochimique           31    0.745  -0.015      7/8    0.0352
    fault_proximity                31    0.754  -0.007      7/8    0.0352
    upstream_source                31    0.759  -0.001      7/8    0.0352
    ...
    confluence                     31    0.777  +0.016      7/8    0.0352
    slope_break                    31    0.796  +0.036      7/8    0.0352
```

| critère | avant (28 riv., biaisé) | après (31 riv.) |
|---|---|---|
| `low_gradient` | −0,075 | **−0,097** |
| `slope_break` | +0,023 | **+0,036** |
| `anomalie_geochimique` | −0,014 | −0,015 |
| `upstream_source` | +0,010 | −0,001 |

H1 reste **non confirmée** : les deux indices de disponibilité sont muets
(−0,015 et −0,001). Ce qui reste : `low_gradient`, poids 0,044, le deuxième
plus léger du modèle, porte à lui seul dix pour cent du rang médian ; et
`slope_break`, poids 0,158, **le plus lourd**, nuit.

La reprise ne compte pas comme un essai supplémentaire : c'est la même analyse
pré-inscrite, relancée sur des données corrigées, et elle remplace la
précédente plutôt qu'elle ne s'y ajoute. Total inchangé : 12.

---

## H2 — Le pouvoir prédictif de `low_gradient` est-il un artefact d'accessibilité ?

**Posée le 18/09/2026, avant tout résultat. Code `7bbbcc5`.**

### La question

`low_gradient` porte le classement. Avant d'en tirer quoi que ce soit sur l'or,
il faut écarter une explication concurrente — et elle est gênante.

### Le raisonnement

Nos quarante-huit témoins sont des sites d'orpaillage **de loisir**. On y
accède à pied depuis une route, on y tient debout dans l'eau, on y passe
l'après-midi. Les guides ne recensent pas les gorges inaccessibles, ils
recensent les endroits où l'on peut aller.

Or les tronçons à pente faible sont précisément ceux qui sont accessibles :
fond de vallée large, route qui longe la rivière, berge praticable. **Si
`low_gradient` est en partie un indicateur d'accessibilité, alors une part de
notre 0,761 ne dit rien de l'or — le modèle prédirait où l'on prospecte, pas
où l'on trouve.**

Le test est possible parce que `acces_m` — la distance à la voie la plus proche
— est calculé et exporté, mais **délibérément exclu du score**. Il n'entre dans
aucun critère. On peut donc classer les témoins sur cette seule variable, comme
on les classe sur le score.

### La prédiction

**Le rang médian des témoins sur l'accessibilité seule sera nettement au-dessus
de 0,5** — je m'attends à 0,65–0,80. Le biais de recrutement est trop évident
pour ne pas exister.

Ce qui compte n'est donc pas *s'il* existe, mais **son ampleur relative** :

- accessibilité ≥ 0,75, proche du score (0,761) → le soupçon est sérieux, une
  large part du résultat peut s'expliquer sans or, et il faudra un test
  conditionnel (comparer le témoin aux seuls tronçons aussi accessibles que
  lui) avant de croire quoi que ce soit ;
- accessibilité entre 0,55 et 0,70 → biais réel mais partiel : le modèle fait
  mieux que l'accessibilité seule, et la différence est ce qu'il apporte ;
- accessibilité ≤ 0,55 → le soupçon tombe, et `low_gradient` dit probablement
  quelque chose de physique.

### Ce qui la réfute

Une accessibilité proche de 0,5 réfute le raisonnement entier — les témoins ne
seraient pas biaisés vers l'accessible, et mon explication concurrente
n'existerait pas.

### La commande

```bash
./orp reponderer --champ acces --sortie controle-acces.txt
./orp reponderer --champ pente_locale --sortie controle-pente.txt
```

Deux contrôles : l'accessibilité, et la pente locale seule — pour voir combien
du 0,761 tient à la seule platitude du tronçon, indépendamment de tout le
reste du modèle.

### Essais dépensés

14 (12 + ces deux contrôles). Seuil applicable : 0,05 / 14 ≈ 0,0036.

### Résultat — 18/09/2026, code `b2bc55a`

| ce qui classe les témoins | rang médian par cours d'eau |
|---|---|
| le modèle entier, onze critères | **0,761** |
| proximité d'une voie, seule | **0,744** |
| pente locale, seule | **0,828** |

**La prédiction tombe juste, et c'est la mauvaise nouvelle.** J'annonçais
0,65–0,80 pour l'accessibilité : elle vaut 0,744, à la frontière de la branche
« soupçon sérieux ». Le modèle entier ne fait pas mieux qu'une distance à la
route.

Pire, et non prévu : **la pente locale seule, variable brute et non pondérée,
classe les témoins mieux que le modèle entier** — 0,828 contre 0,761, avec 8/8
régions au-dessus du hasard (p = 0,0039) contre 7/8 pour le modèle. Dix
critères de plus font perdre sept centièmes.

### Ce qui sauve le modèle, et qu'il faut dire en même temps

Un fait du dépôt, vérifiable : **l'Eure à Chartres — la Beauce, donc plate —
plafonne à 0,200** et sert de zone stérile de contrôle. Si la platitude seule
produisait le score, l'Eure serait notée haut. Elle ne l'est pas : la
disponibilité l'en empêche.

D'où la lecture cohérente des deux résultats, H1 compris :

- **entre régions** (Eure crayeuse contre Salat pyrénéen), la disponibilité
  fait tout le travail, et le contrôle en zones connues le mesure ;
- **à l'intérieur d'une région aurifère**, elle ne varie plus, et c'est la
  géométrie qui classe — dominée par la pente.

Et cela **explique le résultat nul de H1** : aucun de nos quarante-huit témoins
n'est en zone stérile. Il n'existe aucun contraste de disponibilité dans
l'échantillon, donc aucune puissance pour juger les gîtes ou l'arsenic.
L'ablation ne disait pas « ces indices sont inutiles », elle disait « ce test
ne peut rien en dire ». Je l'avais écrit pour le piégeage, à tort ; c'était
vrai de la disponibilité.

### Essais dépensés

14. Seuil applicable : 0,05 / 14 ≈ 0,0036.

---

## H3 — Le modèle bat-il la pente locale, témoin par témoin ?

**Posée le 19/09/2026, avant tout résultat. Code `b2bc55a`.**

### La question

Les agrégats de H2 comparent deux médianes calculées séparément. Ils ne disent
pas si, **pour un témoin donné**, le modèle fait mieux ou moins bien que la
pente seule. C'est pourtant la seule formulation qui tranche : les dix autres
critères ajoutent-ils quelque chose, ou diluent-ils le seul signal utile ?

### Pourquoi pas l'appariement

La méthode naturelle — ne comparer un témoin qu'aux tronçons *aussi plats et
aussi accessibles que lui* — a été implémentée puis écartée à l'essai : elle
échoue précisément là où il faudrait. Un témoin situé à l'extrême des deux
variables n'a aucun comparable dans sa fenêtre et se trouve écarté. Or c'est le
cas de beaucoup de sites de loisir, plats **et** accessibles par construction.
Sur banc synthétique, tous les témoins étaient rejetés.

La comparaison appariée du **même témoin sous deux classements** n'a pas ce
défaut : chaque témoin fournit un écart, aucun n'est perdu.

### La prédiction

**Le modèle perdra.** Écart médian par cours d'eau entre **−0,10 et 0,00**, et
victoire sur **moins de la moitié** des cours d'eau.

C'est la conclusion qui découle de H2, et je la pose telle quelle plutôt que
d'espérer mieux.

### Ce que chaque issue signifie

- **écart clairement négatif, victoire < 50 %** → les dix autres critères
  diluent le seul signal que le test peut voir. Cela ne condamne pas le modèle
  (voir l'Eure), mais condamne cette validation-ci : elle ne sait mesurer que
  de la géométrie, et une seule variable y suffit ;
- **écart autour de zéro** → le modèle n'ajoute ni ne retranche, il reformule
  la pente de façon compliquée ;
- **écart positif, victoire > 50 %** → ma lecture de H2 est fausse, et
  l'agrégat masquait un apport réel. Ce serait une bonne surprise.

### La commande

```bash
./orp reponderer --contre pente_locale --sortie contre-pente.txt
./orp reponderer --contre acces --sortie contre-acces.txt
```

### Essais dépensés

16 (14 + ces deux comparaisons). Seuil applicable : 0,05 / 16 ≈ 0,003.

### Résultat — 19/09/2026, code `dc01fdc`

46 témoins, 31 cours d'eau, 8 régions.

| le modèle contre… | écart médian par cours d'eau | le modèle l'emporte sur |
|---|---|---|
| `pente_locale` | **−0,049** | 13/31 (p = 0,86) |
| `acces` | +0,088 | 19/31 (p = 0,14) |

**La prédiction est confirmée, sur les deux points.** J'annonçais un écart entre
−0,10 et 0,00 : il vaut −0,049. J'annonçais une victoire sur moins de la moitié
des cours d'eau : 13 sur 31, soit 42 %. C'est la première prédiction juste de
cette série, et celle que j'aurais préféré manquer.

### Le chiffre qui n'est dans aucun des deux rapports

Le test inverse. La pente l'emporte sur 18/31 cours d'eau, **p = 0,24** — pas
significatif non plus. La formulation exacte n'est donc pas « la pente bat le
modèle », mais :

> **Le modèle et la pente locale seule sont statistiquement indiscernables.**

Ce qui est le constat le plus sévère possible pour dix critères supplémentaires :
non pas qu'ils nuisent, mais qu'ils n'ajoutent *rien de mesurable*.

Contre l'accessibilité, le modèle fait nominalement mieux (+0,088, 19/31), mais
p = 0,14, et par région c'est 4/8 — exactement pile ou face. Il se place donc
entre les deux variables brutes, sans se distinguer nettement de l'une ni de
l'autre.

### Ce que ça ne dit pas

Cela ne condamne pas le modèle, et il faut être précis sur la portée. Trois
échelles, trois verdicts :

- **région** — y a-t-il de l'or ici ? Testé par les quatre zones de contrôle,
  pas par les témoins. L'Eure crayeuse plafonne à 0,20 : **établi** ;
- **tronçon dans sa fenêtre** — où sur cette rivière ? C'est ce que les témoins
  testent : **indiscernable de la pente seule** ;
- **200 m** — quel banc de graviers ? **Non testé**, faute de vérité terrain.

### Conclusion : ce jeu de témoins est épuisé

Il a dit tout ce qu'il pouvait dire, et deux biais l'empêchent d'en dire plus :

1. **aucun témoin en zone stérile** — pas de contraste sur la disponibilité,
   donc aucune puissance pour juger la moitié du modèle ;
2. **recrutement confondu avec la mesure** — des sites de loisir sont plats et
   accessibles par construction, exactement ce que le modèle récompense.

**Continuer à régler les poids sur ces témoins reviendrait à ajuster du bruit et
un biais de recrutement.** Le journal s'arrête ici pour cette voie.

### Ce qui débloquerait la suite, par ordre de valeur

1. **Des relevés de terrain avec leurs négatifs** (carnet `front/terrain/`).
   Seule route vers l'échelle du tronçon, et seule donnée non confondue :
   tes négatifs seront sur les mêmes rivières, aux mêmes accès, avec les mêmes
   pentes que tes positifs.
2. **Des zones de contrôle stériles supplémentaires**, pour renforcer la seule
   échelle où le modèle est établi — une seule Eure fonde peu.
3. **La géologie au 1/50 000**, qui remplacerait le critère `placer_host`
   alimenté au millionième. Indépendant de tout ce qui précède.

### Essais dépensés

18. Seuil applicable : 0,05 / 18 ≈ 0,0028.

---

## Clôture : ce que le verdict a changé dans l'outil

Le verdict de H3 a décidé de la forme du produit de terrain. Puisqu'à
l'intérieur d'une rivière aurifère le score ne classe pas mieux que la pente
seule, afficher « 0,71 » debout dans l'eau donnerait une précision qu'il n'a
pas. L'application de terrain (`front/terrain/`) ne montre donc plus un score
mais :

- le **rang** du tronçon parmi ceux de sa rivière et à moins de 2 km — une
  lecture relative, qui est tout ce que la validation autorise à cette échelle ;
- ce que chaque critère **encode**, dit en clair et vérifiable à l'œil : la
  pente comparée à l'équilibre du lit porte l'étiquette « signal le plus
  fiable », les mécanismes de piégeage « à vérifier sur place », la source
  amont et l'arsenic « contexte : quelle rivière, pas où » ;
- un **protocole** fixe (trois bâtées jusqu'au bedrock) dont les issues sont
  les boutons du collecteur.

Chaque relevé fige le score, le rang, la version du code et la façon dont la
position a été obtenue. Ce sont ces relevés — avec leurs négatifs — qui
rouvriront ce journal, à l'échelle des 200 m que rien n'a encore testée.
