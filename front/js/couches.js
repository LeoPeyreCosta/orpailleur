/* Fonds de carte de la Geoplateforme IGN (service ouvert, sans cle depuis 2024).
 *
 * Les couches historiques sont le coeur du dispositif de reconnaissance : la
 * comparaison entre l'etat actuel et les photos de 1950-65 ou la carte
 * d'etat-major fait apparaitre les paleo-chenaux, les bras morts et les
 * anciens chantiers d'orpaillage que la vegetation a depuis recouverts.
 */
const GEOPF_WMTS =
  'https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0' +
  '&LAYER={layer}&STYLE={style}&TILEMATRIXSET=PM&FORMAT={format}' +
  '&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}';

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
    style: 'normal', format: 'image/jpeg', maxZoom: 15,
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
    .replace('{style}', def.style)
    .replace('{format}', def.format);
  return L.tileLayer(url, {
    maxZoom: def.maxZoom || 19,
    attribution: ATTRIBUTION_IGN,
    // Les couches historiques ne couvrent pas tout le territoire : on evite
    // les tuiles grises en laissant le fond transparent.
    errorTileUrl: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
  });
}
