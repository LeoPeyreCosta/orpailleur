/* Symboles de substances du BRGM, en clair.
 *
 * La base livre "Au, Sb" la ou un utilisateur lit "Or, Antimoine". Le premier
 * symbole de la liste est la substance principale, les suivants sont
 * accessoires -- distinction qui compte : un gite dont l'or n'est qu'un
 * sous-produit n'a pas la meme portee qu'un gite aurifere proprement dit.
 */
'use strict';

const SUBSTANCES = {
  Au: 'or', Ag: 'argent', Cu: 'cuivre', Pb: 'plomb', Zn: 'zinc',
  Sn: 'étain', W: 'tungstène', Sb: 'antimoine', As: 'arsenic',
  Fe: 'fer', Mn: 'manganèse', Ni: 'nickel', Co: 'cobalt', Cr: 'chrome',
  Hg: 'mercure', Bi: 'bismuth', Mo: 'molybdène', U: 'uranium',
  Li: 'lithium', Be: 'béryllium', Nb: 'niobium', Ta: 'tantale',
  Ti: 'titane', Al: 'aluminium', Mg: 'magnésium', Sr: 'strontium',
  Ba: 'barytine', F: 'fluorine', S: 'soufre', P: 'phosphates',
  K: 'potasse', Na: 'sel',
  Py: 'pyrite', Gr: 'graphite', Kln: 'kaolin', Asb: 'amiante',
  Tc: 'talc', Gy: 'gypse', Qz: 'quartz', Fsp: 'feldspath',
  Diat: 'diatomite', Perl: 'perlite', Ca: 'calcaire',
};

/** Sépare une liste de substances en principale et accessoires, en clair. */
function lireSubstances(brut) {
  if (!brut) return null;
  const symboles = String(brut).split(/[,;/+]/).map((s) => s.trim()).filter(Boolean);
  if (!symboles.length) return null;

  const nommer = (sym) => {
    const nom = SUBSTANCES[sym] || SUBSTANCES[sym.replace(/\d+$/, '')];
    return nom ? `${nom} (${sym})` : sym;
  };
  return {
    principale: nommer(symboles[0]),
    accessoires: symboles.slice(1).map(nommer),
    contientOr: symboles.some((s) => s === 'Au'),
    orPrincipal: symboles[0] === 'Au',
  };
}
