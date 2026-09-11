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

const FONDS = [
  {
    id: 'plan',
    nom: 'Plan IGN',
    layer: 'GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2',
    style: 'normal', format: 'image/png', maxZoom: 19,
  },
  {
    id: 'ortho',
    nom: 'Photo aérienne actuelle',
    layer: 'ORTHOIMAGERY.ORTHOPHOTOS',
    style: 'normal', format: 'image/jpeg', maxZoom: 20,
    note: 'Repérage des bancs de graviers et du substratum affleurant.',
  },
  {
    id: 'ortho1950',
    nom: 'Photo aérienne 1950-1965',
    layer: 'ORTHOIMAGERY.ORTHOPHOTOS.1950-1965',
    style: 'normal', format: 'image/png', maxZoom: 18,
    note: 'Avant enrésinement et recalibrage : anciens placers et chenaux visibles.',
  },
  {
    id: 'scan50_1950',
    nom: 'Carte topographique de 1950',
    layer: 'GEOGRAPHICALGRIDSYSTEMS.MAPS.SCAN50.1950',
    style: 'normal', format: 'image/jpeg', maxZoom: 16,
    note: 'Avant recalibrage des cours d\'eau et enrésinement.',
  },
  {
    id: 'etatmajor10',
    nom: "État-major au 1/10 000 (1820-1866)",
    layer: 'GEOGRAPHICALGRIDSYSTEMS.ETATMAJOR10',
    style: 'normal', format: 'image/jpeg', maxZoom: 16,
    note: 'Bien plus fine que la 1/40 000 : lavoirs et travaux y sont lisibles.',
  },
  {
    id: 'etatmajor',
    nom: "État-major au 1/40 000 (1820-1866)",
    layer: 'GEOGRAPHICALGRIDSYSTEMS.ETATMAJOR40',
    style: 'normal', format: 'image/jpeg', maxZoom: 15,
    note: 'Couverture nationale, mentionne parfois sablières et anciens travaux.',
  },
  {
    // Le nom sans prefixe, longtemps utilise ici, n'existe pas : la couche
    // etait servie vide, sans aucune erreur. Identifiant reel releve par la
    // commande "sonder" sur les capacites WMTS.
    id: 'cassini',
    nom: 'Carte de Cassini (XVIIIe)',
    layer: 'BNF-IGNF_GEOGRAPHICALGRIDSYSTEMS.CASSINI',
    // Style, matrice et plage de zoom restent a confirmer par « sonder » :
    // une couche diffusee par un partenaire n'emploie pas forcement 'normal'.
    style: 'normal', format: 'image/jpeg', matrice: 'PM', minZoom: 6, maxZoom: 14,
  },
  {
    id: 'osm',
    nom: 'OpenStreetMap',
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
