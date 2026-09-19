/* Fonds de carte de la Geoplateforme IGN (service ouvert, sans cle depuis 2024).
 *
 * Les couches historiques sont le coeur du dispositif de reconnaissance : la
 * comparaison entre l'etat actuel et les photos de 1950-65 ou la carte
 * d'etat-major fait apparaitre les paleo-chenaux, les bras morts et les
 * anciens chantiers d'orpaillage que la vegetation a depuis recouverts.
 */
const GEOPF_WMTS =
  'https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0' +
  '&LAYER={layer}&STYLE={style}&TILEMATRIXSET={matrice}&FORMAT={format}' +
  '&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}';

// Image transparente d'un pixel, substituee par Leaflet aux tuiles refusees.
const TUILE_VIDE =
  'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';

const ATTRIBUTION_IGN =
  '<a href="https://geoservices.ign.fr/">IGN — Géoplateforme</a>';

// Table officielle des dates de prise de vue, par departement et par campagne.
// L'orthophoto « actuelle » n'a pas UNE annee : c'est une mosaique de campagnes
// departementales, et l'IGN ne publie pas -- a notre connaissance, et le
// sondage des capacites WMTS le confirmera -- de couche interrogeable donnant
// le millesime par tuile. Ce document est la source de verite.
const DATES_PVA =
  'https://data.geopf.fr/annexes/ressources/fiches/photographies-aeriennes-RVB/'
  + 'geoportail_dates_des_prises_de_vues_aeriennes-RVB.pdf';

const FONDS = [
  {
    id: 'plan',
    nom: 'Plan IGN',
    layer: 'GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2',
    style: 'normal', format: 'image/png', maxZoom: 19,
    periode: 'carte, mise à jour continue',
  },
  {
    id: 'ortho',
    nom: 'Photo aérienne actuelle',
    layer: 'ORTHOIMAGERY.ORTHOPHOTOS',
    style: 'normal', format: 'image/jpeg', maxZoom: 20,
    periode: 'millésimes variés',
    detail: 'Mosaïque de campagnes départementales : l\u2019année varie d\u2019un\ndépartement à l\u2019autre. Ouvrir le tableau officiel des dates de prise de vue.',
    dates: DATES_PVA,
    note: 'Repérage des bancs de graviers et du substratum affleurant.',
  },
  {
    id: 'ortho1950',
    nom: 'Photo aérienne 1950-1965',
    layer: 'ORTHOIMAGERY.ORTHOPHOTOS.1950-1965',
    style: 'normal', format: 'image/png', maxZoom: 18,
    periode: '1950-1965',
    note: 'Avant enrésinement et recalibrage : anciens placers et chenaux visibles.',
  },
  {
    id: 'scan50_1950',
    nom: 'Carte topographique de 1950',
    layer: 'GEOGRAPHICALGRIDSYSTEMS.MAPS.SCAN50.1950',
    style: 'normal', format: 'image/jpeg', maxZoom: 16,
    periode: '1950',
    note: 'Avant recalibrage des cours d\'eau et enrésinement.',
  },
  {
    id: 'etatmajor10',
    nom: "État-major au 1/10 000 (1820-1866)",
    layer: 'GEOGRAPHICALGRIDSYSTEMS.ETATMAJOR10',
    style: 'normal', format: 'image/jpeg', maxZoom: 16,
    periode: '1820-1866',
    note: 'Bien plus fine que la 1/40 000 : lavoirs et travaux y sont lisibles.',
  },
  {
    id: 'etatmajor',
    nom: "État-major au 1/40 000 (1820-1866)",
    layer: 'GEOGRAPHICALGRIDSYSTEMS.ETATMAJOR40',
    style: 'normal', format: 'image/jpeg', maxZoom: 15,
    periode: '1820-1866',
    note: 'Couverture nationale, mentionne parfois sablières et anciens travaux.',
  },
  // La carte de Cassini a ete retiree : diffusee par un partenaire et non par
  // l'IGN, ses parametres (identifiant, style, matrice) n'ont jamais pu etre
  // confirmes par « sonder », et la couche se chargeait blanche. Un fond qui
  // ne rend rien vaut moins qu'un fond absent -- il fait croire a une zone
  // sans donnee. A reintroduire si un jour la couche repond vraiment.
  {
    id: 'osm',
    nom: 'OpenStreetMap',
    periode: 'carte, mise à jour continue',
    url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    maxZoom: 19,
    attribution: '&copy; contributeurs <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  },
];

function creerFond(def) {
  if (def.url) {
    return L.tileLayer(def.url, {
      maxZoom: def.maxZoom || 19,
      attribution: def.attribution || '',
    });
  }
  const url = GEOPF_WMTS
    .replace('{layer}', def.layer)
    .replace('{style}', def.style || 'normal')
    .replace('{matrice}', def.matrice || 'PM')
    .replace('{format}', def.format);

  const couche = L.tileLayer(url, {
    minZoom: def.minZoom || 0,
    maxZoom: def.maxZoom || 19,
    attribution: ATTRIBUTION_IGN,
    // Les couches historiques ne couvrent pas tout le territoire : on evite
    // les tuiles grises en laissant le fond transparent.
    errorTileUrl: TUILE_VIDE,
  });

  // Un fond qui echoue reste blanc, sans le moindre message : c'est ainsi
  // qu'un identifiant errone est passe inapercu. On compte donc les tuiles.
  //
  // Une tuile refusee emet "tileerror", puis "tileload" quand Leaflet charge
  // l'image de remplacement : compter les chargements donnait autant de
  // succes que d'echecs, et le detecteur ne detectait jamais rien. On ne
  // retient donc comme reussite qu'une tuile dont la source n'est pas cette
  // image de remplacement.
  couche._bilan = { reussites: 0, echec: 0 };
  couche.on('tileload', (e) => {
    if (e.tile && e.tile.src !== TUILE_VIDE) couche._bilan.reussites += 1;
  });
  couche.on('tileerror', () => { couche._bilan.echec += 1; });
  return couche;
}
