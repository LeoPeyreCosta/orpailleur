# Zones de contrôle

## Tout lancer d'un coup

**Double-cliquez `Controler.command`**, ou dans un terminal :

```bash
./orp controler                 # ~10 min par zone, tronçons de 300 m
./orp controler --rapide        # ~3x plus rapide, encaissement neutralisé
./orp controler --zone eure     # une seule zone
```

Produit `controle.txt` — un rapport unique contenant les quatre analyses, leur
validation, un tableau comparatif et un verdict. C'est ce fichier à renvoyer.
Les GeoJSON de chaque zone atterrissent dans `front/data/controle/` et
s'ouvrent depuis la carte.

---

Quatre emprises pour confronter le modèle à ce qui est connu. Elles ne testent
pas la même chose, et la dernière est la plus importante.

Un modèle qui note bien là où il y a de l'or n'est pas encore validé : encore
faut-il qu'il **rejette** là où il n'y en a pas. Sans zone stérile, on ne
mesure que sa capacité à dire oui.

---

## 1. Le Salat, autour de Saint-Girons (Ariège) — 111 km²

```bash
./orp analyser --bbox 1.09,42.95,1.22,43.04 \
    --sortie front/data/salat.geojson --rapport front/data/salat.txt
```

**Ce qui est connu.** Le Salat et l'Ariège sont les deux principales rivières
aurifères du département. L'orpaillage y est attesté depuis l'Antiquité
gallo-romaine et resta actif jusqu'au XVIIᵉ siècle ; Diodore de Sicile
mentionne déjà l'extraction d'or par les Tectosages en Gaule méridionale. Le
tronçon de Saint-Girons à la confluence avec la Garonne est le mieux documenté.

**Ce que le modèle doit produire.** Des scores élevés sur le Salat lui-même,
pas seulement sur ses affluents — c'est ici que se vérifie la correction du
biais d'échelle. La commande `valider` doit y trouver des témoins.

## 2. Saint-Yrieix-la-Perche et l'Isle (Haute-Vienne, Dordogne) — 190 km²

```bash
./orp analyser --bbox 1.04,45.48,1.26,45.58 \
    --sortie front/data/saint-yrieix.geojson --rapport front/data/saint-yrieix.txt
```

**Ce qui est connu.** District aurifère majeur du Limousin : Lauriéras, Le
Bourneix, Cheni, traversé par l'Isle de Jumilhac-le-Grand au Chalard. Ce sont
des gisements **filoniens**, pas des placers — la région porte surtout des
gisements primaires, les placers se concentrant sur ses marges périgourdines.
L'Isle y porte trois des témoins d'orpaillage de
[`config/temoins_orpaillage.csv`](config/temoins_orpaillage.csv).

**Emprise corrigée le 26 novembre 2026.** L'emprise d'origine,
`1.14,45.44,1.27,45.52` (94 km²), passait au sud du district : Lauriéras, Le
Bourneix et Cheni, qu'elle citait, restaient au nord, hors de la fenêtre
d'analyse. L'emprise actuelle les contient, avec l'Isle et la ville de
Saint-Yrieix ; c'est aussi celle de la démonstration en ligne. Les mesures
consignées avant cette date dans [`DONNEES.md`](DONNEES.md) et
[`docs/hypotheses.md`](docs/hypotheses.md) portent sur l'ancienne emprise.

Analysées le même jour avec `analyser` (tronçons de 200 m), les deux emprises
donnent :

| emprise | tronçons | score moyen | maximum | disponibilité moyenne |
|---|---|---|---|---|
| ancienne, `1.14,45.44,1.27,45.52` | 872 | 0,148 | 0,547 | 0,469 |
| actuelle, `1.04,45.48,1.26,45.58` | 1 751 | 0,189 | 0,645 | 0,571 |

Les huit meilleurs tronçons de l'emprise actuelle sont sur l'Isle, en aval des
gîtes des Fouilloux, du Fouillou, des Renardières (faille du Bourneix) et de
Nouzilléras.

Le contrôle complet relancé sur cette emprise est consigné en fin de document,
dans [Dernier passage](#dernier-passage--26-novembre-2026).

**Ce que le modèle doit produire.** Une disponibilité élevée partout, puisque
les sources primaires sont nombreuses et proches. Le classement se joue donc
sur le seul facteur de piégeage : c'est la zone qui teste la géomorphologie.

## 3. Le Gardon d'Anduze (Gard) — 88 km²

```bash
./orp analyser --bbox 3.95,44.03,4.07,44.11 \
    --sortie front/data/gardon.geojson --rapport front/data/gardon.txt
```

**Ce qui est connu.** Rivière cévenole d'orpaillage de loisir, drainant le
socle des Cévennes. Régime méditerranéen à crues violentes — or la littérature
montre que l'or ne transite que lorsqu'une crue disloque le pavage du lit.

**Ce que le modèle doit produire.** Un contraste marqué entre les gorges
amont, qui évacuent, et les élargissements aval, qui déposent. C'est la zone
qui teste le critère d'encaissement.

## 4. L'Eure autour de Chartres (Beauce) — 100 km² — **zone stérile**

```bash
./orp analyser --bbox 1.42,48.40,1.55,48.49 \
    --sortie front/data/eure.geojson --rapport front/data/eure.txt
```

**Ce qui est connu.** Bassin parisien, craie et calcaires. Aucun socle, aucun
filon possible, aucun gîte recensé. **Il n'y a pas d'or ici, et il ne peut pas
y en avoir.**

**Ce que le modèle doit produire.** Des scores effondrés — le facteur de
disponibilité doit tomber au plancher de 0,12, quelle que soit la beauté des
méandres de l'Eure, qui n'en manque pas.

**C'est le test décisif.** Si cette zone produit des cibles au-dessus du seuil,
le modèle est un détecteur de jolies rivières, pas de rivières aurifères.

---

## Lecture des résultats

Pour chaque zone, trois choses à regarder.

**La répartition par classe de largeur**, affichée en fin d'analyse : si une
classe s'effondre, c'est la calibration qu'il faut interroger, pas la rivière.

**Le rapport texte**, qui nomme pour chaque cible l'indice amont et sa
distance. Une cible dont l'indice est « ancienne mine aurifère à 3 km » vaut
mieux qu'une cible portée par la seule géométrie.

**La validation** :

```bash
./orp valider --entree front/data/salat.geojson
```

Elle confronte le facteur de piégeage aux anciens travaux alluvionnaires
connus, en les écartant du calcul pour que l'évaluation ne soit pas circulaire.
En dessous d'une dizaine de témoins, elle le dit : rien n'est statistiquement
fondé.

## Comparaison entre zones

Le score est **absolu**, pas relatif à l'emprise : les quatre analyses sont
donc directement comparables. Le score moyen de l'Eure doit être inférieur
d'un ordre de grandeur à celui du Salat. Si ce n'est pas le cas, le rapport à
regarder est celui des deux facteurs — piégeage contre disponibilité — que la
fiche de chaque tronçon affiche séparément.

## Dernier passage : 26 novembre 2026

`./orp controler`, tronçons de 300 m, code `8e31b77`. Pendant l'analyse du
Gardon, le service Hub'Eau n'a pas répondu dans le délai de 90 s et le critère
d'arsenic y est resté inconnu ; la ligne du Gardon vient donc d'un second
passage, `./orp controler --zone gardon`, le même jour.

| zone | attendu | tronçons | score moyen | maximum | cibles (≥ 0,30) | disponibilité | piégeage |
|---|---|---|---|---|---|---|---|
| Salat | riche | 696 | 0,105 | 0,400 | 27 | 0,217 | 0,334 |
| Saint-Yrieix et l'Isle | riche | 1 270 | 0,183 | 0,622 | 226 | 0,568 | 0,318 |
| Gardon d'Anduze | moyen | 596 | 0,102 | 0,497 | 14 | 0,150 | 0,389 |
| Eure | stérile | 287 | 0,053 | 0,194 | 0 | 0,066 | 0,304 |

Verdict du rapport : aucune cible dans l'Eure ; le score moyen des deux zones
aurifères (0,144) vaut 2,7 fois celui de l'Eure ; seuil conseillé 0,29, pour
0,30 configuré.

Zone par zone, au regard de ce qui était attendu :

- **Salat** : le cours principal marque — le meilleur tronçon de la zone est
  sur le Salat (0,400), comme le quatrième. Sa disponibilité reste faible
  (0,217) : sur l'emprise de contexte, 10 des 97 occurrences du BRGM sont
  aurifères.
- **Saint-Yrieix et l'Isle** : disponibilité élevée (0,568), comme attendu ;
  quatre des cinq meilleures cibles sont sur l'Isle.
- **Gardon d'Anduze** : les cinq meilleurs tronçons sont sur le Gardon
  lui-même (« le Gard » dans la BD TOPO), remontés par le critère d'arsenic :
  sans lui, au premier passage, le maximum de la zone était de 0,328. Le
  rapport ne mesure pas directement le contraste entre gorges et élargissements
  attendu sur cette zone.
- **Comparaison** : l'attente écrite ci-dessus, un score moyen de l'Eure
  inférieur d'un ordre de grandeur à celui du Salat, n'est **pas** atteinte :
  le rapport n'est que de 2,0 (0,053 contre 0,105). La séparation tient au
  maximum (0,194 contre 0,400) et aux cibles (aucune contre 27), pas à la
  moyenne.
