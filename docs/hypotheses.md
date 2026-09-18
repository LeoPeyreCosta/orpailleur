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

### Résultat

*À remplir après exécution. Ne pas modifier ce qui précède.*
