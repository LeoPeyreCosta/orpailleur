# Le modèle de score

Ce document détaille ce que calcule `orpailleur` et pourquoi. Les références
bibliographiques sont dans [`REFERENCES.md`](../REFERENCES.md), le registre des
données dans [`DONNEES.md`](../DONNEES.md), et les hypothèses testées, avec
leurs verdicts, dans [`hypotheses.md`](hypotheses.md).

## La chaîne de traitement

1. **Récupérer** le réseau hydrographique (BD TOPO de l'IGN, repli
   OpenStreetMap).
2. **Orienter l'écoulement** à partir du MNT RGE ALTI, et non d'un attribut
   déclaratif — sans amont/aval fiable, aucun autre critère n'a de sens.
3. **Reconstituer des brins continus** en suivant, à chaque confluence, le
   contributeur dominant, puis les découper en tronçons analysables.
4. **Calculer un profil en long** par brin, corrigé du bruit du MNT et des
   contre-pentes aberrantes.
5. **Noter onze critères** indépendants, chacun dans `[0, 1]`.
6. **Agréger** en un score, et **exporter** un GeoJSON que la carte affiche,
   filtre et re-pondère en direct.

## La structure du modèle

Le score n'est pas une somme de critères. Les critères répondent à deux
questions distinctes, dont l'une conditionne l'autre :

```
score  =  piégeage  ×  ( 0,12 + 0,88 × disponibilité )
```

- **Disponibilité** — *de l'or peut-il arriver ici ?* Source primaire dans le
  bassin amont, arsenic mesuré dans le sédiment, proximité d'un accident
  tectonique.
- **Piégeage** — *s'en dépose-t-il ici ?* Tous les critères géomorphologiques,
  plus la nature du lit.

Les critères de **piégeage** sont agrégés par une **moyenne de puissance**
(exposant 3), non par une moyenne arithmétique. Ils sont *substituables* : un
méandre piège l'or, **ou** une rupture de pente, **ou** une confluence, **ou**
un resserrement de vallée — ce sont des voies alternatives vers le même
résultat physique. Les moyenner revenait à exiger qu'un tronçon soit bon sur
les huit à la fois, ce qu'aucun tronçon réel n'est : le facteur restait plat
autour de 0,15 sur quatre paysages radicalement différents.

Le produit entre les deux facteurs traduit une dépendance réelle : le plus beau
piège du monde ne retient rien si rien ne passe. Une somme autoriserait la
compensation — dans la version additive, un tronçon sans aucune source amont
marquait 0,66, au-dessus du seuil de cible : le modèle recommandait de
prospecter un endroit qu'il savait stérile, parce que la forme du lit y était
belle.

Le plancher de 0,12 n'est pas nul à dessein : l'inventaire des gîtes est
incomplet, et l'absence d'indice recensé n'est pas une preuve d'absence de
minéralisation. Quand la géologie n'a pas pu être consultée du tout, la
disponibilité vaut 0,55 — ni crédit ni pénalité — et le champ `confiance` le
signale.

Le code est dans [`orpailleur/scoring/model.py`](../orpailleur/scoring/model.py).

## Les onze critères

Les poids par défaut sont dans [`config/sources.yml`](../config/sources.yml).
Ils sont renormalisés à l'intérieur de chaque facteur, et un critère qui n'a
pas pu être calculé est écarté au lieu de compter pour zéro.

| Critère | Facteur | Question de terrain | Poids |
|---|---|---|---|
| `slope_break` | piégeage | Le bief passe-t-il d'une pente raide à une pente calme ? | 0,18 |
| `meander_inner_bend` | piégeage | Le tracé forme-t-il un virage propice à un banc de convexité ? | 0,16 |
| `stream_power_drop` | piégeage | La puissance spécifique chute-t-elle vers l'aval ? | 0,12 |
| `confluence` | piégeage | Le tronçon est-il juste en aval d'une confluence qui compte ? | 0,12 |
| `confinement` | piégeage | La vallée est-elle assez encaissée pour que les alluvions restent minces ? | 0,10 |
| `width_expansion` | piégeage | Le lit s'élargit-il après un étranglement ? | 0,08 |
| `placer_host` | piégeage | Le lit repose-t-il sur des alluvions, proches du substratum ? | 0,06 |
| `low_gradient` | piégeage | La pente locale est-elle plus faible que le régime propre à ce cours d'eau ? | 0,05 |
| `upstream_source` | disponibilité | Le bassin amont draine-t-il un gîte, une ancienne mine, ou une formation favorable ? | 0,12 |
| `anomalie_geochimique` | disponibilité | Le sédiment du lit, en amont ou à proximité, est-il anormalement riche en arsenic ? | 0,12 |
| `fault_proximity` | disponibilité | Un accident tectonique — donc un filon possible — passe-t-il à proximité ? | 0,03 |

Chaque tronçon exporté porte **ses onze sous-scores séparément**. Le score
global n'est jamais une boîte noire : la carte affiche la contribution de
chaque critère, et les curseurs permettent de rejouer la pondération
instantanément, sans relancer l'analyse.

## L'arsenic, seule mesure du modèle

Tous les autres indices de disponibilité sont **déduits** : une lithologie rend
un filon plausible, un gîte recensé le rend certain quelque part en amont. Or
l'inventaire BRGM recense ce que l'industrie a jugé exploitable **en roche** —
vingt gîtes aurifères sur le district filonien de Saint-Yrieix, un seul sur le
Salat, zéro sur le Gardon d'Anduze, alors que ce sont les deux dernières qu'on
orpaille. Aucun réglage de poids ne corrige cela : le défaut est dans la donnée
d'entrée.

Une teneur relevée dans le sédiment du lit ne dit pas ce qu'on a cherché : elle
dit ce qu'il y a. L'or n'est pas analysé en routine, l'arsenic l'est (Hub'Eau,
qualité des cours d'eau) — et l'arsénopyrite accompagne l'or dans les filons
hercyniens.

Quatre choix méritent d'être connus :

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
qui a été prélevé est au fond régional. L'arsenic *trace* l'or, il ne l'est
pas : une anomalie franche désigne une minéralisation en amont, mais une teneur
de fond n'exclut rien — l'or existe sans arsenic, une station représente tout
un sous-bassin, et la teneur d'un sédiment dépend de la granulométrie et du
protocole autant que de la roche.

Laisser une mesure de fond compter pour zéro revenait à ce que le silence d'un
indice indirect annule un gîte aurifère recensé. Sur le contrôle, le Salat
perdait ainsi les deux tiers de ses cibles. Une note retenue s'étale donc de
0,5 — anomalie à peine marquée, ni crédit ni pénalité — à 1,0 pour une anomalie
franche.

## La hiérarchie des indices amont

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

## Pourquoi l'encaissement de la vallée

L'or se dépose au contact du substratum. Ce qui rend un tronçon exploitable
n'est donc pas seulement la qualité du piège, mais l'épaisseur de matériau
au-dessus de ce contact : trente centimètres de graviers sur bedrock se
travaillent, dix mètres de remplissage non.

Cette épaisseur ne se mesure pas depuis un MNT, mais la largeur du fond de
vallée la trahit. L'outil sonde donc une section en travers de part et d'autre
du lit et cherche à quelle distance le terrain se relève. L'optimum n'est pas
au plus étroit : une gorge évacue tout et n'offre que des marmites, une plaine
alluviale enfouit. Entre les deux, la vallée qui alterne resserrements et
petits élargissements est la configuration classique des placers exploitables.

Le seuil qui marque la sortie du fond de vallée suit la taille du cours d'eau —
cinq mètres au-dessus du lit sont négligeables dans la vallée de l'Hérault et
hors d'atteinte au bord d'un ruisseau.

## La rive à prospecter

La fiche d'un tronçon indique quelle berge remonter. La mention découle du
signe de la courbure : dans un virage, la charge dense coupe au plus court et
se dépose à l'intrados.

## Fondements scientifiques, en bref

Le modèle a été confronté à la littérature publiée ;
[`REFERENCES.md`](../REFERENCES.md) cite les travaux et dit ce que chacun a
changé dans le code. En résumé :

- la chute de teneur vers l'aval est portée par la **dilution** dans le
  sédiment stérile, non par une décroissance en distance — l'or perd 0,01 à
  0,1 % de sa masse par kilomètre, donc il ne disparaît pas, il se répartit ;
- la structure **disponibilité × piégeage** correspond à un opérateur *fuzzy
  AND*, forme canonique d'un facteur conditionnant dans la littérature de
  cartographie de prospectivité ;
- la concentration opère à l'échelle du **banc (10-100 m)** et du **bief
  (> 1000 m)**, ce qui encadre le choix de segmentation ;
- l'atténuation reprend la structure de l'**équation de Hawkes (1976)**,
  standard de la géochimie d'exploration.

## Limites à connaître

- **L'inventaire BRGM recense des gisements, pas des placers.** Le contrôle sur
  zones connues l'a montré nettement : 1 gîte aurifère sur 14 sur le Salat,
  première rivière aurifère de l'Ariège ; 0 sur 24 sur le Gardon d'Anduze,
  rivière d'orpaillage. Le critère `upstream_source` est donc structurellement
  affamé là où l'or est justement alluvionnaire, et le modèle favorise les
  districts filoniens. C'est la limite la plus sérieuse de l'outil, et elle ne
  se corrige pas par un réglage de poids : il y faudrait une source de données
  que le BRGM ne diffuse pas en WFS. L'arsenic mesuré la compense en partie.
- Le réseau hydrographique est acquis sur une emprise **élargie de 6 km**
  (`segmentation.marge_amont_m`), parce que la source primaire d'un tronçon est
  presque toujours en amont, donc hors de la fenêtre demandée. Seuls les
  tronçons de la fenêtre sont scorés et exportés.
- La géologie et les gîtes, eux, sont pris **beaucoup plus large**
  (`segmentation.marge_contexte_m`, 30 km par défaut) : ce sont des couches
  légères, là où le réseau coûte cher. Une tête de réseau posée sur le bord de
  l'emprise acquise n'est pas une source mais une **coupure** — le point où un
  bassin qu'on n'a pas acquis se déverse dans le réseau connu. Le modèle lui
  attribue la géologie du **bassin versant topographique** qui l'alimente
  (BD TOPO), dont on retranche la fenêtre déjà lue, avec une décote ; à défaut,
  un demi-disque amont (`segmentation.rayon_contexte_m`), plus grossier mais
  orienté dans la bonne direction. Sans cela, le Salat — qui entre dans
  n'importe quelle fenêtre en drainant déjà des centaines de km² de socle
  pyrénéen — était jugé sur les six derniers kilomètres de son bassin, donc
  déclaré stérile faute d'avoir été regardé.
- La largeur du lit est **mesurée** sur le polygone de surface en eau de la
  BD TOPO quand il existe, et estimée par `classe_de_largeur` sinon — les
  petits écoulements n'y figurent qu'en ligne. La fiche indique lequel des deux
  s'applique. Elle n'est jamais mesurée sur un plan d'eau : le polygone d'un
  étang est celui de l'étang, pas du ruisseau qui le traverse. Quatre critères
  en dépendent (`meander_inner_bend`, `width_expansion`, `low_gradient`,
  `confinement`).
- Les critères de pente sont **neutres à l'échelle** : un fleuve et un ruisseau
  sont jugés chacun à son propre régime. `slope_break` note la chute *relative*
  de pente, sans bonus de raideur absolue ; `low_gradient` compare la pente
  locale à celle qu'appelle la largeur du lit (un ruisseau de 2 m coule à 3 %,
  un fleuve de 35 m à 0,2 %). La commande `analyser` affiche une répartition
  du score par classe de largeur : si une classe s'effondre, c'est la
  calibration qu'il faut interroger, pas la rivière.
- Le score est **absolu**, pas relatif à l'emprise : une zone médiocre ne
  produit pas de bonnes cibles par simple effet de classement.
- Un tronçon noyé dans une **retenue** ou un étang est disqualifié, non
  pénalisé à la marge : son score est réduit d'un facteur 0,15 quelles que
  soient ses qualités géométriques. L'eau y stagne, les fines recouvrent le
  fond, et l'or se retrouve sous des mètres de vase.
- L'**accessibilité** (distance à la voie la plus proche) est un attribut, pas
  un critère : elle ne dit rien de la présence d'or, seulement de l'effort pour
  aller voir.
- La géologie harmonisée du BRGM au 1/50 000 ne couvre pas uniformément le
  territoire ; à défaut, la carte au 1/1 000 000 est bien plus grossière.
- L'outil ignore totalement le volet réglementaire. La prospection en cours
  d'eau relève du code minier et d'arrêtés préfectoraux, et l'autorisation du
  propriétaire riverain est requise : cette vérification reste entièrement à la
  charge de l'utilisateur.
