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
| **Hub'Eau `analyse_pc`, support 6** | **arsenic mesuré dans le sédiment de lit** | API REST, `bbox` + `fields` |
| **IGN `bassin_versant_topographique`** | bassin réel d'une tête de réseau coupée | WFS 2.0, JSON |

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

**Compensation trouvée, et intégrée le 13/09/2026** : Hub'Eau expose des
analyses d'arsenic **dans le sédiment de lit**, et pas seulement dans l'eau.

Le sondage du 13/09 a tranché trois questions d'un coup :

| question | réponse |
|---|---|
| le filtre `bbox` fonctionne-t-il sur les analyses ? | **oui** — 409 sur l'emprise du Salat |
| le support sédiment existe-t-il ? | **oui** — `code_support=6`, 50 810 enregistrements pour la seule Haute-Vienne |
| l'or lui-même est-il analysé ? | **non** — 0 enregistrement. C'est l'arsenic ou rien |

Le paramètre `fields` renvoie exactement ce qu'il faut :
`latitude, longitude, resultat, symbole_unite, libelle_station`.

**Le support est décisif**, et c'est le point que la première lecture avait
manqué. L'arsenic *dissous* (support 3) dépend du pH, du débit et de la
saison — il ne dit presque rien du bassin. L'arsenic du *sédiment* (support 6)
est la signature du bassin qui l'a produit. Le module n'interroge que le
second, et rejette toute analyse dont l'unité n'est pas une masse par masse :
mélanger des mg/kg à des µg/L fabriquerait des anomalies de trois ordres de
grandeur.

Ce n'est toujours pas la base de l'Inventaire minier — 300 000 analyses, 0,5 à
3 échantillons/km², restreintes au socle. C'est un réseau de surveillance de la
qualité de l'eau, donc bien plus lâche, et détourné de son objet. Mais c'est la
**première donnée du modèle qui mesure au lieu de déduire**, et elle est
librement accessible.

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

### 1 quater. Ce que le millionième dit vraiment (sondé le 14/09/2026)

La sonde imprime désormais, zone par zone, les descriptions publiées par
`LITHO_1M_SIMPLIFIEE` et la classe que chacune reçoit. Deux enseignements, dont
un qui contredit l'hypothèse que j'avais formée.

**Le vocabulaire fonctionne.** « Granites », « Schistes et grès », « Gneiss »
sont bien rangés en encaissant favorable ; « Craie », « Argiles »,
« Calcaires, marnes et gypse » en défavorable. J'avais supposé un mot manquant
dans la liste : c'est faux.

**La résolution, elle, ne suit pas.** Le Gardon d'Anduze draine le socle des
Cévennes, et sur son emprise la carte au millionième ne publie que trois
polygones : « Grès » et « Calcaires, marnes et gypse », tous sédimentaires.
Ce n'est pas une erreur de classement, c'est la carte qui lisse la limite du
socle à cette échelle. Symétriquement, Saint-Yrieix est couvert par **un seul
polygone** « Gneiss » : ses 633 tronçons reçoivent donc tous un indice
lithologique, et c'est là toute son avance dans le verdict — un artefact
d'échelle, pas une différence géologique.

C'est la justification la plus solide qu'on ait de reprendre la carte au
1/50 000 (voir « Écartées »). Aucun réglage ne compensera trois polygones là
où il en faudrait des centaines.

**Correction apportée** : la couche publie la famille lithologique dans un
champ à part (« Gneiss | Roches Métamorphiques | 10 »). Le classement l'utilise
désormais en rattrapage, ce qui reconnaît tout encaissant métamorphique dont le
nom de roche n'est pas dans la liste. Les roches *magmatiques* en sont
délibérément exclues : les granites portent des filons et sont déjà nommés,
mais les basaltes et trachytes du Massif central sont magmatiques et stériles.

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

### 6. IGN BD TOPO — `bassin_versant_topographique` — **intégrée**

*Trouvée puis sondée le 13/09/2026. Répond en WFS 2.0, `lon,lat`, JSON.*

Le sondage a corrigé deux attentes. La couche **ne porte aucun champ de
surface** — sans importance, on a la géométrie, donc l'aire se calcule. Et elle
est à l'échelle de la **zone hydrographique BD Carthage** (code `P628`) :
quatre polygones sur une emprise de travail. Trop grossier pour donner un
bassin par tronçon — la surface drainée reste estimée par la loi de Hack — mais
exactement la bonne échelle pour une tête de réseau coupée, qui est l'usage
décisif. Le demi-disque amont reste en repli si le service est muet.

`BDTOPO_V3:bassin_versant_topographique`, thème HYDROGRAPHIE, édition du
15/03/2026, sur `data.geopf.fr` — **le service, le format et le mode d'accès
que l'outil utilise déjà** pour le réseau, les surfaces en eau et les routes.
Champs annoncés : code hydrographique, code du bassin fluvial, toponyme, liens
vers le cours d'eau principal, code BD Carthage.
[Documentation](https://bdtopoexplorer.ign.fr/bassin_versant_topographique) ·
[Sandre / BD TOPAGE](https://www.data.gouv.fr/datasets/bassins-versant-topographiques-metropole-2025-bd-topage-r)

**Ce que ça corrige.** Le modèle repose aujourd'hui sur deux approximations
grossières, et cette seule couche les remplace toutes les deux par de la
géométrie exacte :

1. **La surface drainée** est estimée par la longueur du chevelu cumulé en
   amont, via la loi de Hack. Elle entre dans l'équation de dilution et dans la
   puissance spécifique. Un polygone de bassin versant donne la surface, au
   lieu de la déduire d'une relation empirique.
2. **L'amont régional** — le socle dont descend un cours d'eau entrant déjà
   formé dans la fenêtre — est deviné dans un *demi-disque* ouvert vers
   l'amont. C'est un pis-aller assumé, et il est grossier : le demi-disque
   déborde sur les bassins voisins et en manque des morceaux. Le bassin versant
   d'une tête de réseau coupée par le bord donne l'emprise réelle du terrain
   qui l'alimente ; croisée avec la lithologie régionale, elle dit exactement
   sur quelles roches coule l'eau qui arrive, au lieu de le supposer.

C'est le gain le plus important accessible sans changer de mode d'exécution :
même service, même format, aucune donnée locale à stocker.

**À établir par sondage** : le nom exact des champs de surface, et si la couche
répond sur une emprise de travail sans saturer le plafond d'objets.

### 7. Anciens travaux miniers — Géorisques

*Trouvée le 13/09/2026. Non sondée.*

`https://www.georisques.gouv.fr/services` (WFS) et
`http://mapsref.brgm.fr/wxs/risques/bdrisques`.
[Doc API](https://www.georisques.gouv.fr/doc-api) ·
[Bases](https://www.georisques.gouv.fr/donnees/bases-de-donnees)

Attention à ne pas confondre deux bases : **BDCavités** recense explicitement
les cavités *hors mines*, et ne sert donc à rien ici ; les **travaux miniers**
eux-mêmes — puits, galeries, emprises d'anciennes exploitations — relèvent des
cartes informatives d'aléa minier de Géorisques.

L'intérêt est le même que celui du LiDAR (§2), par une voie beaucoup moins
coûteuse : un secteur déjà travaillé par les anciens est la confirmation la
plus directe qu'il y avait quelque chose à y prendre. La réserve est que ces
cartes couvrent les bassins à risque d'effondrement — charbon, fer, sel — et
probablement mal les chantiers d'orpaillage, qui ne menacent personne.

### 8. BSS — Banque du Sous-Sol

Plus de 800 000 ouvrages : forages, puits, sondages, avec des **logs
lithologiques validés donnant la nature et l'épaisseur des terrains
traversés**.
[InfoTerre](https://infoterre.brgm.fr/page/banque-sol-bss) ·
[data.gouv](https://www.data.gouv.fr/datasets/bss-ouvrages-de-la-banque-du-sous-sol-brgm)

Un forage en fond de vallée donne l'**épaisseur réelle des alluvions** — la
grandeur que le critère d'encaissement estime aujourd'hui par sondages
altimétriques en travers, et dont dépend la question pratique : le bedrock
est-il atteignable ? La densité en fond de vallée alluviale reste à vérifier,
et aucune API REST n'est documentée ; le téléchargement est départemental.

### 9. OpenStreetMap — anciens travaux, piste faible

`historic=mine`, `historic=mine_shaft`, `man_made=adit`, `man_made=mineshaft`.
Interrogeables par Overpass, déjà une dépendance de l'outil (repli
hydrographique). Gratuit à essayer, mais la couverture est bénévole donc
inégale, et rien ne garantit qu'un chantier alluvionnaire antique soit
cartographié. À tenter en complément, jamais comme source principale.

### 10. Témoins d'orpaillage — **la seule vérité terrain non circulaire**

*Rassemblés le 14/09/2026 : `config/temoins_orpaillage.csv`, 48 sites.*

La validation par les gîtes du BRGM tourne à vide. Elle ne retient comme témoin
alluvionnaire qu'un gîte aurifère à moins de 60 m d'un cours d'eau — sans ce
filtre, on validerait un modèle d'or filonien avec les gîtes filoniens qu'il a
déjà en entrée. Or le BRGM catalogue précisément des gîtes filoniens, à flanc
de coteau : **sur les quatre zones de contrôle, un seul témoin passe le
filtre**, et un rang médian calculé sur un point ne fonde rien.

Les sites d'orpaillage ont la propriété qui manquait : ils sont indépendants
des entrées du modèle, et portent sur l'or *alluvionnaire*.

| Région | Cours d'eau retenus |
|---|---|
| Ariège | Salat (zone autorisée Saint-Girons–Prat-Bonrepaux), Arize, Ariège, Lèze |
| Gard | Gardons d'Alès, d'Anduze, de Mialet, de Saint-Jean ; Galeizon, Cèze, Luech, Ganière, Vidourle |
| Bretagne | triangle d'or Mûr-de-Bretagne / Loudéac / Pontivy : Oust, Lié, Blavet, Evel |
| Limousin | Aurence (orpaillage médiéval attesté), Isle, Auvézère, Vézère |
| Massif central | Allier, Alagnon, Jordanne, Truyère, Cère, Sioule, Dore |
| Alpes et Est | Arly, Chéran, Fier, Doubs, Loue, Rhin |

**Ce qu'ils valent.** Pour l'essentiel de la littérature d'orpaillage de
loisir : guides, associations, sites marchands. Imprécis — à l'échelle d'une
rivière ou d'un tronçon entre deux communes — et non vérifiés. La colonne
`fiabilite` gradue : *haute* pour un fait officiel ou historique (zone
autorisée par arrêté, pratique attestée, trouvaille datée), *moyenne* pour un
tronçon nommé cité de façon concordante, *faible* pour une rivière citée sans
précision.

**Pas de coordonnées dans le fichier** : les écrire de mémoire produirait de la
fausse précision. `valider --temoins` géocode à la commune via l'API Adresse,
puis rattache chaque témoin au tronçon du **cours d'eau nommé** le plus proche.
C'est le nom qui fait le travail que la coordonnée ne peut pas faire.

Deux pièges trouvés à l'essai et corrigés : comparer des sous-chaînes
rattachait « le Gard » au Gardon d'Anduze ; et le repli par la distance
rattachait l'Arize, absente de l'emprise, au Salat qui passait là. Un témoin
mal rattaché fausse la validation dans le sens le plus insidieux — il la fait
paraître bonne.

---

## Écartées, et pourquoi

- **Carte géologique harmonisée au 1/50 000 (vecteur)** — *écartée en
  septembre, rouverte le 13/09/2026.* La seule couche lithologique servie par
  `geoservices.brgm.fr/geologie` est `LITHO_1M_SIMPLIFIEE`, au millionième,
  beaucoup trop grossière : douze polygones sur l'emprise du Salat. Or la
  classe lithologique décide de la disponibilité, donc de tout le classement.
  La base **BD Charm-50** existe en vecteur harmonisé, et le point d'entrée
  `geoservices.brgm.fr/odmgm` est annoncé comme service de téléchargement
  INSPIRE : il sert peut-être ces couches que le point d'entrée `geologie` ne
  publie pas. La sonde teste désormais quatre hypothèses de nommage. Si elles
  échouent toutes, le repli reste le téléchargement départemental depuis
  InfoTerre, avec stockage local.
  [BD Charm-50](https://infoterre.brgm.fr/formulaire/telechargement-cartes-geologiques-departementales-150-000-bd-charm-50)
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
