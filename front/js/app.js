/* Orpailleur — carte de ciblage.
 *
 * Le fichier GeoJSON produit par le pipeline porte, pour chaque troncon, ses
 * sous-scores a plat (s_*). La carte peut donc rejouer la ponderation en local,
 * sans aller-retour serveur : deplacer un curseur reclasse instantanement tout
 * le reseau, ce qui permet de tester une hypothese de prospection en direct.
 */
'use strict';

const ETAT = {
  serveurPresent: false, // api/jeux a repondu : le serveur Node est la
  derniereZone: null,    // dernier nom de zone emporte, propose a nouveau
  donnees: null,       // FeatureCollection chargee
  criteres: [],        // [{cle, libelle, poids}]
  poids: {},           // ponderation courante
  poidsModele: {},     // ponderation d'origine, pour le bouton de remise a zero
  seuil: 0,
  couche: null,        // L.geoJSON des troncons
  fondPrincipal: null,
  fondCompare: null,
  positionPoignee: 0.5,
  gites: null,          // L.layerGroup des occurrences
  emprise: null,        // emprise selectionnee, [minLon, minLat, maxLon, maxLat]
  apercuEmprise: null,  // rectangle Leaflet de l'emprise retenue
  travail: null,        // identifiant de l'analyse en cours
  sondage: null,        // minuterie d'interrogation
};

/* ------------------------------------------------------------------ carte -- */

// Emprise de la France metropolitaine, faute de mieux : c'est le perimetre de
// l'outil, et non une region choisie. Des qu'un jeu de donnees est charge,
// « chargerJeu » recadre sur lui ; la recherche de lieu, elle, permet d'aller
// ou l'on veut sans partir d'un point arbitraire.
const FRANCE = [[41.30, -5.20], [51.15, 9.60]];

const carte = L.map('carte', { zoomControl: true, preferCanvas: true })
  .fitBounds(FRANCE);
// En bas a GAUCHE, l'echelle passait sous le panneau et restait illisible.
L.control.scale({ imperial: false, position: 'bottomright' }).addTo(carte);

function appliquerFond(select, cible) {
  const def = FONDS.find((f) => f.id === select.value) || FONDS[0];
  if (ETAT[cible]) carte.removeLayer(ETAT[cible]);
  ETAT[cible] = creerFond(def);
  ETAT[cible].addTo(carte);
  if (cible === 'fondPrincipal') ETAT[cible].bringToBack();
  if (ETAT.couche) ETAT.couche.bringToFront();
  surveillerFond(ETAT[cible], def);
  majMillesime();
  return def;
}

/** Signale un fond qui ne rend aucune tuile, au lieu de le laisser blanc. */
function surveillerFond(couche, def) {
  const zone = document.getElementById('etat-fond');
  if (!zone) return;
  zone.hidden = true;
  setTimeout(() => {
    if (!couche._bilan || !carte.hasLayer(couche)) return;
    const { reussites, echec } = couche._bilan;
    // Une couche a couverture partielle refuse des tuiles tout en en servant
    // d'autres : on n'alerte que si aucune tuile n'a abouti.
    if (reussites > 0 || echec === 0) return;
    const zoom = carte.getZoom();
    const horsPlage = (def.minZoom && zoom < def.minZoom) || (def.maxZoom && zoom > def.maxZoom);
    zone.hidden = false;
    zone.innerHTML = horsPlage
      ? `<b>${def.nom}</b> n'est pas publié à ce niveau de zoom (de ${def.minZoom ?? 0} à ${def.maxZoom ?? 19}).`
      : `<b>${def.nom}</b> ne renvoie aucune tuile (${echec} refusées) : couverture partielle
         sur cette zone, ou paramètres de la couche à vérifier avec <code>./orp sonder</code>.`;
  }, 3500);
}

/* Millesime du ou des fonds affiches.
 *
 * Sur une photo aerienne, savoir DE QUAND elle date change tout : c'est la
 * difference entre un banc de graviers d'aujourd'hui et un paleo-chenal.
 * L'orthophoto « actuelle » n'a toutefois pas une annee unique -- c'est une
 * mosaique de campagnes departementales -- et aucune couche interrogeable ne
 * donne le millesime par tuile. On affiche donc la periode de chaque fond, et
 * l'on renvoie au tableau officiel pour le detail par departement.
 */
function majMillesime() {
  const zone = document.getElementById('millesime');
  // Compact a dessein : deux pastilles cote a cote doivent tenir sur la carte
  // sans deborder. Le nom du fond passe en infobulle, la periode seule reste
  // lisible d'un coup d'oeil -- c'est elle qu'on cherche.
  const chip = (def, cote) => {
    if (!def) return '';
    const corps = `${cote}<b>${def.periode || '—'}</b>`;
    return def.dates
      ? `<a class="millesime__fond" href="${def.dates}" target="_blank" rel="noopener"
            title="${def.detail || def.nom}">${corps}<span class="millesime__lien">↗</span></a>`
      : `<span class="millesime__fond" title="${def.nom}">${corps}</span>`;
  };
  const principal = FONDS.find((f) => f.id === document.getElementById('fond-principal').value);
  const compare = document.getElementById('active-comparateur').checked
    ? FONDS.find((f) => f.id === document.getElementById('fond-compare').value)
    : null;

  zone.hidden = !principal;
  zone.innerHTML = compare
    ? chip(principal, '<i>gauche</i>') + chip(compare, '<i>droite</i>')
    : chip(principal, '');
}

function remplirSelecteursFonds() {
  for (const [id, defaut] of [['fond-principal', 'plan'], ['fond-compare', 'ortho1950']]) {
    const select = document.getElementById(id);
    select.innerHTML = FONDS
      .map((f) => `<option value="${f.id}">${f.nom}</option>`)
      .join('');
    select.value = defaut;
  }
}

/* --------------------------------------------------- comparateur temporel -- */

function majPoignee() {
  const poignee = document.getElementById('poignee');
  if (poignee.hidden || !ETAT.fondCompare) return;
  const largeur = carte.getSize().x;
  const x = Math.round(largeur * ETAT.positionPoignee);
  poignee.style.left = `${carte.getContainer().getBoundingClientRect().left + x}px`;

  // Le fond de comparaison n'est visible qu'a droite de la poignee.
  //
  // Deux pieges ici, et le second est le plus vicieux.
  //
  // 1. Le decoupage s'exprime dans le repere du CONTENEUR de la couche, lequel
  //    vit dans le « map pane » que Leaflet translate a chaque panoramique. Y
  //    ecrire la coordonnee ecran faisait deriver la coupure d'exactement le
  //    decalage du pane. D'ou containerPointToLayerPoint.
  //
  // 2. `inset()` calcule ses retraits DEPUIS LES BORDS de la boite de
  //    reference. Or un conteneur de couche Leaflet est en position absolue
  //    sans largeur ni hauteur -- ses tuiles, absolues elles aussi, ne le
  //    dimensionnent pas : la boite mesure 0 x 0. Un inset sur une boite nulle
  //    ne laisse rien, et la couche de comparaison etait integralement
  //    masquee, ses vingt-quatre tuiles chargees pour rien. `polygon()`, lui,
  //    pose des sommets en coordonnees absolues dans ce repere, et se moque de
  //    la taille de la boite.
  const hg = carte.containerPointToLayerPoint([0, 0]);
  const bd = carte.containerPointToLayerPoint(carte.getSize());
  const cx = carte.containerPointToLayerPoint([x, 0]).x;
  ETAT.fondCompare.getContainer().style.clipPath =
    `polygon(${cx}px ${hg.y}px, ${bd.x}px ${hg.y}px, `
    + `${bd.x}px ${bd.y}px, ${cx}px ${bd.y}px)`;
}

function activerComparateur(actif) {
  const poignee = document.getElementById('poignee');
  document.getElementById('bloc-comparateur').hidden = !actif;
  poignee.hidden = !actif;

  if (actif) {
    appliquerFond(document.getElementById('fond-compare'), 'fondCompare');
    majPoignee();
  } else if (ETAT.fondCompare) {
    carte.removeLayer(ETAT.fondCompare);
    ETAT.fondCompare = null;
  }
  if (ETAT.couche) ETAT.couche.bringToFront();
  majMillesime();
}

function brancherPoignee() {
  const poignee = document.getElementById('poignee');
  let actif = false;

  const deplacer = (event) => {
    if (!actif) return;
    if (event.cancelable) event.preventDefault();   // sinon la page defile au doigt
    const brut = event.touches ? event.touches[0].clientX : event.clientX;
    const gauche = carte.getContainer().getBoundingClientRect().left;
    const part = (brut - gauche) / carte.getSize().x;
    ETAT.positionPoignee = Math.min(0.98, Math.max(0.02, part));
    majPoignee();
  };

  poignee.addEventListener('mousedown', () => { actif = true; carte.dragging.disable(); });
  poignee.addEventListener('touchstart', () => { actif = true; carte.dragging.disable(); }, { passive: true });
  document.addEventListener('mousemove', deplacer);
  document.addEventListener('touchmove', deplacer, { passive: false });
  const relacher = () => { actif = false; carte.dragging.enable(); };
  document.addEventListener('mouseup', relacher);
  document.addEventListener('touchend', relacher);

  carte.on('move zoom zoomend viewreset resize', majPoignee);
}

/* ------------------------------------------------------ recherche de lieu -- */

/* Base Adresse Nationale : service public, sans cle ni quota d'inscription,
 * deja employe cote Python pour geocoder les communes des temoins. Elle couvre
 * les communes, les LIEUX-DITS (type « locality ») et les adresses, ce qui est
 * exactement ce qu'on cherche : les coins d'orpaillage se designent par un
 * lieu-dit bien plus souvent que par une adresse.
 */
const BAN = 'https://api-adresse.data.gouv.fr/search/';

// Un lieu-dit se regarde de plus pres qu'une commune, une adresse de plus pres
// encore : le zoom d'arrivee suit la precision du resultat.
const ZOOM_PAR_TYPE = { municipality: 12, locality: 14, street: 16, housenumber: 17 };

const RECHERCHE = { marqueur: null, minuterie: null, resultats: [], surligne: -1 };

function fermerSuggestions() {
  const boite = document.getElementById('suggestions');
  boite.hidden = true;
  boite.innerHTML = '';
  RECHERCHE.resultats = [];
  RECHERCHE.surligne = -1;
}

function rendreSuggestions() {
  const boite = document.getElementById('suggestions');
  if (!RECHERCHE.resultats.length) {
    boite.hidden = false;
    boite.innerHTML = '<li class="suggestions__vide">Aucun lieu de ce nom.</li>';
    return;
  }
  boite.hidden = false;
  boite.innerHTML = RECHERCHE.resultats.map((f, i) => {
    const p = f.properties;
    return `<li role="option" data-rang="${i}"${i === RECHERCHE.surligne ? ' class="surligne"' : ''}>
        <b>${p.label}</b><em>${p.context || ''}</em>
      </li>`;
  }).join('');
  boite.querySelectorAll('li[data-rang]').forEach((element) => {
    element.addEventListener('mousedown', (e) => {
      e.preventDefault();                      // ne pas perdre le focus avant le clic
      allerAu(RECHERCHE.resultats[Number(element.dataset.rang)]);
    });
  });
}

async function chercherLieu(texte) {
  if (texte.trim().length < 3) { fermerSuggestions(); return; }
  try {
    const reponse = await fetch(
      `${BAN}?q=${encodeURIComponent(texte.trim())}&limit=7&autocomplete=1`);
    if (!reponse.ok) throw new Error(`HTTP ${reponse.status}`);
    RECHERCHE.resultats = (await reponse.json()).features || [];
    RECHERCHE.surligne = -1;
    rendreSuggestions();
  } catch (erreur) {
    // Un champ qui ne repond rien laisse croire que le lieu n'existe pas :
    // on distingue donc le service injoignable du resultat vide.
    RECHERCHE.resultats = [];
    const boite = document.getElementById('suggestions');
    boite.hidden = false;
    boite.innerHTML = `<li class="suggestions__erreur">Service d\u2019adresses
      injoignable (${erreur.message}). Vérifiez la connexion.</li>`;
  }
}

function allerAu(resultat) {
  if (!resultat) return;
  const [lon, lat] = resultat.geometry.coordinates;
  carte.flyTo([lat, lon], ZOOM_PAR_TYPE[resultat.properties.type] || 13,
              { duration: 0.8 });
  if (RECHERCHE.marqueur) carte.removeLayer(RECHERCHE.marqueur);
  RECHERCHE.marqueur = L.circleMarker([lat, lon], {
    radius: 9, color: '#d8b34a', weight: 2, fillColor: '#d8b34a', fillOpacity: 0.2,
  }).addTo(carte).bindTooltip(resultat.properties.label);
  document.getElementById('lieu').value = resultat.properties.label;
  document.getElementById('vider-lieu').hidden = false;
  fermerSuggestions();
}

function brancherRecherche() {
  const champ = document.getElementById('lieu');
  const vider = document.getElementById('vider-lieu');

  champ.addEventListener('input', () => {
    vider.hidden = !champ.value;
    clearTimeout(RECHERCHE.minuterie);
    // Une requete par frappe saturerait le service : on attend la pause.
    RECHERCHE.minuterie = setTimeout(() => chercherLieu(champ.value), 250);
  });

  champ.addEventListener('keydown', (event) => {
    const n = RECHERCHE.resultats.length;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (!n) return;
      event.preventDefault();
      const pas = event.key === 'ArrowDown' ? 1 : -1;
      RECHERCHE.surligne = RECHERCHE.surligne < 0
        ? (pas > 0 ? 0 : n - 1)
        : (RECHERCHE.surligne + pas + n) % n;
      rendreSuggestions();
    } else if (event.key === 'Enter') {
      event.preventDefault();
      allerAu(RECHERCHE.resultats[RECHERCHE.surligne >= 0 ? RECHERCHE.surligne : 0]);
    } else if (event.key === 'Escape') {
      // Avant le raccourci global, qui annule la selection d'emprise.
      event.stopPropagation();
      fermerSuggestions();
    }
  });

  vider.addEventListener('click', () => {
    champ.value = '';
    vider.hidden = true;
    fermerSuggestions();
    if (RECHERCHE.marqueur) { carte.removeLayer(RECHERCHE.marqueur); RECHERCHE.marqueur = null; }
    champ.focus();
  });

  document.addEventListener('click', (event) => {
    if (!event.target.closest('.recherche')) fermerSuggestions();
  });
}

/* ------------------------------------------------------------- symbologie -- */

const RAMPE = [
  [0.00, [68, 80, 107]],
  [0.35, [79, 127, 122]],
  [0.55, [216, 179, 74]],
  [0.75, [226, 130, 47]],
  [1.00, [214, 53, 59]],
];

function couleurScore(score) {
  const s = Math.max(0, Math.min(1, score));
  for (let i = 1; i < RAMPE.length; i += 1) {
    const [p0, c0] = RAMPE[i - 1];
    const [p1, c1] = RAMPE[i];
    if (s <= p1) {
      const t = (s - p0) / (p1 - p0 || 1);
      const rgb = c0.map((v, k) => Math.round(v + (c1[k] - v) * t));
      return `rgb(${rgb.join(',')})`;
    }
  }
  return `rgb(${RAMPE[RAMPE.length - 1][1].join(',')})`;
}

function styleTroncon(score, largeur) {
  // L'epaisseur traduit la taille du cours d'eau, la couleur le score. Les
  // faire porter toutes deux par le score rendait un fleuve mal note
  // indiscernable d'un fosse : on ne voyait plus le reseau, seulement le
  // classement, et un grand cours d'eau paraissait absent de la carte.
  const taille = Math.min(3, Math.log10(Math.max(largeur || 2, 1) + 1) * 2);
  return {
    color: couleurScore(score),
    weight: 1.4 + taille + score * 4,
    opacity: 0.45 + score * 0.5,
    lineCap: 'round',
  };
}

/* ---------------------------------------------------------------- scoring -- */

/* Doit refleter exactement orpailleur/scoring/model.py : si les deux
 * divergent, les curseurs afficheraient un classement que le pipeline ne
 * produirait jamais. */
const DISPONIBILITE = ['upstream_source', 'anomalie_geochimique', 'fault_proximity'];
const PLANCHER_SANS_SOURCE = 0.12;
const DISPONIBILITE_INCONNUE = 0.55;
const PENALITE_LIT_STAGNANT = 0.15;

// Les critères de piégeage sont substituables : un méandre piège l'or, OU une
// rupture de pente, OU une confluence. Les moyenner exigeait l'excellence sur
// les huit à la fois. La moyenne de puissance récompense l'excellence sur un
// mécanisme — voir EXPOSANT_PIEGEAGE dans scoring/model.py, dont cette valeur
// doit rester la copie exacte.
const EXPOSANT_PIEGEAGE = 3;

function moyennePonderee(props, cles, exposant = 1) {
  // Renormalisation sur les seuls criteres actifs : mettre un poids a zero doit
  // redistribuer son influence, pas ecraser le score global.
  let somme = 0;
  let total = 0;
  for (const cle of cles) {
    const poids = ETAT.poids[cle] || 0;
    if (poids <= 0) continue;
    // `null` = critere non calculable : il sort de la moyenne, qui se
    // renormalise sur les autres. L'ecrire `|| 0` le faisait entrer dans le
    // calcul avec la note la plus basse possible, et la carte affichait des
    // scores tres inferieurs a ceux du pipeline -- assez pour qu'un troncon
    // au-dessus du seuil de cible s'affiche comme n'en etant pas un.
    const valeur = props[`s_${cle}`];
    if (valeur === null || valeur === undefined) continue;
    somme += poids * Math.pow(Math.max(valeur, 0), exposant);
    total += poids;
  }
  return total > 0 ? Math.pow(somme / total, 1 / exposant) : null;
}

function scoreRejoue(props) {
  const cles = ETAT.criteres.map((c) => c.cle);
  const piegeage = moyennePonderee(props, cles.filter((c) => !DISPONIBILITE.includes(c)),
                                   EXPOSANT_PIEGEAGE);
  if (piegeage === null) return 0;

  let dispo = moyennePonderee(props, cles.filter((c) => DISPONIBILITE.includes(c)));
  if (dispo === null) dispo = DISPONIBILITE_INCONNUE;

  props._piegeage = piegeage;
  props._disponibilite = dispo;
  const note = piegeage * (PLANCHER_SANS_SOURCE + (1 - PLANCHER_SANS_SOURCE) * dispo);
  // Retenue ou étang : disqualification, pas pondération. Appliquée ici aussi
  // pour que les curseurs reproduisent exactement le calcul du pipeline.
  return props.lit_stagnant ? note * PENALITE_LIT_STAGNANT : note;
}

function recalculer() {
  if (!ETAT.donnees) return;
  for (const f of ETAT.donnees.features) {
    f.properties._score = scoreRejoue(f.properties);
  }
  rafraichirCarte();
  rafraichirListe();
}

/* --------------------------------------------------------------- rendu -- */

function rafraichirCarte() {
  if (!ETAT.couche) return;
  let visibles = 0;
  ETAT.couche.eachLayer((couche) => {
    const score = couche.feature.properties._score;
    const visible = score >= ETAT.seuil;
    couche.setStyle(visible
      ? styleTroncon(score, couche.feature.properties.largeur_estimee_m)
      : { opacity: 0, weight: 0 });
    if (visible) visibles += 1;
  });
  document.getElementById('compte-affiche').textContent =
    `${visibles} tronçon${visibles > 1 ? 's' : ''} affiché${visibles > 1 ? 's' : ''} sur ${ETAT.donnees.features.length}`;
}

function nombre(valeur, unite = '', decimales = 2) {
  if (valeur === null || valeur === undefined) return '—';
  const n = typeof valeur === 'number' ? valeur.toFixed(decimales).replace('.', ',') : valeur;
  return `${n}${unite}`;
}

function contenuPopup(props) {
  const score = props._score;
  const lignes = ETAT.criteres
    .filter((c) => (ETAT.poids[c.cle] || 0) > 0)
    .map((c) => {
      const valeur = props[`s_${c.cle}`] || 0;
      return `<tr>
          <td>${c.libelle}</td>
          <td class="barre"><i style="width:${(valeur * 100).toFixed(0)}%;
              background:${couleurScore(valeur)}"></i></td>
          <td class="val">${valeur.toFixed(2).replace('.', ',')}</td>
        </tr>`;
    })
    .join('');

  return `
    <div class="popup">
      <h3>${props.nom}</h3>
      <p class="popup__score" style="color:${couleurScore(score)}">
        score ${score.toFixed(3).replace('.', ',')}
        <small>confiance ${props.confiance || '—'}</small>
      </p>
      <p class="popup__facteurs">
        <span>piégeage <b>${(props._piegeage ?? 0).toFixed(2).replace('.', ',')}</b></span>
        <span class="popup__fois">×</span>
        <span>disponibilité <b>${(props._disponibilite ?? 0).toFixed(2).replace('.', ',')}</b></span>
      </p>
      ${props.lit_stagnant ? `<p class="popup__alerte">Lit en ${props.nature_du_lit} —
          l'or y est enfoui sous les fines. Score fortement minoré.</p>` : ''}
      <p class="popup__rive">Rive à prospecter : <b>${props.intrados}</b>${
        props.acces_m != null ? ` — accès à ${props.acces_m} m` : ''}</p>
      ${props.anomalie_station ? `<p class="popup__indice">
          Arsenic dans le sediment : <b>${props.anomalie_station}</b>${props.anomalie_km != null ? ` — ${props.anomalie_km} km` : ''}
        </p>` : ''}
      ${props.indice_amont ? `<p class="popup__indice">
          Indice en amont : <b>${props.indice_amont}</b>${props.indice_amont_km != null ? ` — ${props.indice_amont_km} km` : ''}
          ${props.indice_amont_detail ? `<br><span class="popup__detail">${props.indice_amont_detail}</span>` : ''}
        </p>` : ''}
      <table class="popup__criteres">${lignes}</table>
      <dl class="popup__faits">
        <dt>Sinuosité</dt><dd>${nombre(props.sinuosite, '', 2)}</dd>
        <dt>Pente locale</dt><dd>${props.pente_locale === null ? '—' : nombre(props.pente_locale * 100, ' %')}</dd>
        <dt>Pente amont</dt><dd>${props.pente_amont === null ? '—' : nombre(props.pente_amont * 100, ' %')}</dd>
        <dt>Largeur du lit</dt><dd>${nombre(props.largeur_estimee_m, ' m', 1)}${
          props.largeur_mesuree ? ' <small>mesurée</small>' : ' <small>estimée</small>'}</dd>
        <dt>Chevelu amont</dt><dd>${nombre(props.chevelu_amont_km, ' km', 2)}</dd>
        <dt>Fond de vallée</dt><dd>${props.largeur_vallee_m ? nombre(props.largeur_vallee_m, ' m', 0) : '&gt; 320 m'}</dd>
        ${props.acces_m != null ? `<dt>Accès le plus proche</dt><dd>${props.acces_m} m</dd>` : ''}
        <dt>Altitude</dt><dd>${nombre(props.altitude_m, ' m', 0)}</dd>
      </dl>
    </div>`;
}

function rafraichirListe() {
  const liste = document.getElementById('liste-cibles');
  const meilleurs = [...ETAT.donnees.features]
    .filter((f) => f.properties._score >= ETAT.seuil)
    .sort((a, b) => b.properties._score - a.properties._score)
    .slice(0, 40);

  let precedent = null;
  liste.innerHTML = meilleurs.map((f, i) => {
    const p = f.properties;
    // Le nom seul ne distingue rien quand une riviere fournit vingt troncons :
    // on ne le repete pas, et l'altitude situe l'amont de l'aval.
    const memeRiviere = p.nom === precedent;
    precedent = p.nom;
    const reperes = [p.intrados];
    if (p.altitude_m != null) reperes.push(`${Math.round(p.altitude_m)} m d'alt.`);
    if (p.acces_m != null) reperes.push(`accès ${p.acces_m} m`);
    return `<li data-id="${p.id}"${memeRiviere ? ' class="suite"' : ''}>
        <span class="rang">${i + 1}</span>
        <span class="pastille" style="background:${couleurScore(p._score)}"></span>
        <span class="corps">
          <b>${p.nom}</b>
          <em>${p._score.toFixed(3).replace('.', ',')} · ${reperes.join(' · ')}</em>
        </span>
      </li>`;
  }).join('') || '<li class="vide">Aucun tronçon au-dessus du seuil.</li>';

  const troncon = (id) => {
    let trouve = null;
    ETAT.couche.eachLayer((c) => { if (c.feature.properties.id === id) trouve = c; });
    return trouve;
  };

  liste.querySelectorAll('li[data-id]').forEach((element) => {
    const id = Number(element.dataset.id);
    element.addEventListener('click', () => {
      const couche = troncon(id);
      if (!couche) return;
      carte.fitBounds(couche.getBounds(), { maxZoom: 16, padding: [80, 80] });
      couche.openPopup();
    });
    // Survoler la ligne designe le troncon sur la carte. Sans cela, rien ne
    // dit lequel des vingt troncons homonymes on regarde.
    element.addEventListener('mouseenter', () => {
      const couche = troncon(id);
      if (couche) couche.setStyle({ color: '#ffffff', weight: 6, opacity: 1 });
    });
    element.addEventListener('mouseleave', () => {
      const couche = troncon(id);
      if (!couche) return;
      const p = couche.feature.properties;
      couche.setStyle(p._score >= ETAT.seuil
        ? styleTroncon(p._score, p.largeur_estimee_m)
        : { opacity: 0, weight: 0 });
    });
  });
}

/* ------------------------------------------------------------- curseurs -- */

function construireCurseurs() {
  const hote = document.getElementById('curseurs');
  hote.innerHTML = ETAT.criteres.map((c) => `
    <label class="curseur">
      <span>${c.libelle} <b id="v-${c.cle}">${(ETAT.poids[c.cle] * 100).toFixed(0)}</b></span>
      <input type="range" data-cle="${c.cle}" min="0" max="0.4" step="0.01"
             value="${ETAT.poids[c.cle]}">
    </label>`).join('');

  hote.querySelectorAll('input[type=range]').forEach((input) => {
    input.addEventListener('input', () => {
      const cle = input.dataset.cle;
      ETAT.poids[cle] = Number(input.value);
      document.getElementById(`v-${cle}`).textContent = (ETAT.poids[cle] * 100).toFixed(0);
      recalculer();
    });
  });
}

/* ---------------------------------------------------------------- gites -- */

/* Symbologie minière conventionnelle : marteaux croisés pour une exploitation,
 * losange pour un indice. La forme porte la nature de l'objet, la couleur la
 * substance. Un liseré clair entoure chaque symbole, sans quoi il disparaît
 * sur une orthophoto sombre comme sur une carte ancienne pâle.
 *
 * La version précédente posait une classe CSS sur un <span>, élément inline
 * auquel width et height ne s'appliquent pas : seule la bordure s'affichait,
 * d'où les petites ellipses sombres. */
const OR = '#e8b849';
const AUTRE = '#8493a8';

function iconeGite(props) {
  const aurifere = props.aurifere;
  const fond = aurifere ? OR : AUTRE;
  const taille = aurifere ? 26 : 21;          // l'or mérite d'être vu en premier
  const trait = '#10141b';

  const corps = props.genre === 'mine'
    ? `<circle cx="12" cy="12" r="9.5" fill="${fond}" stroke="${trait}" stroke-width="1.6"/>
       <g stroke="${trait}" stroke-linecap="round" fill="none">
         <path d="M15.8 16.8 L9.2 9.6" stroke-width="1.9"/>
         <path d="M8.2 16.8 L14.8 9.6" stroke-width="1.9"/>
         <path d="M7.2 10.6 L10.6 6.9" stroke-width="3"/>
         <path d="M16.8 10.6 L13.4 6.9" stroke-width="3"/>
       </g>`
    : `<path d="M12 2.6 L21.4 12 L12 21.4 L2.6 12 Z"
             fill="${fond}" stroke="${trait}" stroke-width="1.6"/>
       ${aurifere ? `<circle cx="12" cy="12" r="3" fill="${trait}" opacity="0.55"/>` : ''}`;

  return L.divIcon({
    className: 'gite-marqueur',
    iconSize: [taille, taille],
    iconAnchor: [taille / 2, taille / 2],
    popupAnchor: [0, -taille / 2],
    html: `<svg viewBox="0 0 24 24" width="${taille}" height="${taille}"
                style="filter:drop-shadow(0 0 1.5px rgba(255,255,255,.85))">${corps}</svg>`,
  });
}

async function chargerGites(nom) {
  if (ETAT.gites) { carte.removeLayer(ETAT.gites); ETAT.gites = null; }
  if (!nom) return;

  let donnees;
  try {
    const reponse = await fetch(`data/${nom}`);
    if (!reponse.ok) return;          // absence de gites : cas normal
    donnees = await reponse.json();
  } catch (erreur) {
    return;
  }

  ETAT.gites = L.layerGroup(donnees.features.map((f) => {
    const [lon, lat] = f.geometry.coordinates;
    return L.marker([lat, lon], { icon: iconeGite(f.properties), riseOnHover: true })
      .bindPopup(ficheGite(f.properties), { maxWidth: 320 });
  }));

  if (document.getElementById('afficher-gites').checked) ETAT.gites.addTo(carte);
}

/* Noms des champs publiés par le BRGM. Plusieurs sont des codes numériques
 * dont les tables de correspondance ne sont pas diffusées : on les nomme et on
 * les affiche quand même, marqués comme tels, pour permettre le recoupement
 * avec SIG Mines France plutôt que de les taire. */
const CHAMPS_GITE = {
  nom_gite: 'Nom', nom_site: 'Site',
  c_substance: null, substance: null,          // déjà présentées en clair
  c_type: 'Type de gîte', c_morpho: 'Morphologie', c_gito: 'Typologie gîtologique',
  c_statut: 'Statut', c_exploit: "Mode d'exploitation",
  c_group: 'Groupe', c_groupe: 'Groupe',
  taille: 'Taille', ordre: 'Ordre',
  production: 'Production', ressources: 'Ressources', potentiel: 'Potentiel',
  id_site: 'Identifiant du site', id_exploitation: "Identifiant d'exploitation",
  id_unique: 'Identifiant unique', identifiant: 'Identifiant', gid: null,
};

// Champs dont la valeur est un code non documenté.
const CHAMPS_CODES = new Set(['c_type', 'c_morpho', 'c_gito', 'c_statut',
                              'c_exploit', 'c_group', 'c_groupe', 'taille', 'ordre']);

function ficheGite(p) {
  const champs = p.champs || {};
  const unite = champs.unite || '';

  const quantites = ['production', 'ressources', 'potentiel']
    .filter((c) => champs[c])
    .map((c) => `<dt>${CHAMPS_GITE[c]}</dt><dd>${champs[c]} ${unite}</dd>`)
    .join('');

  const autres = Object.entries(champs)
    .filter(([cle]) => CHAMPS_GITE[cle] && !['production', 'ressources', 'potentiel',
                                             'nom_gite', 'nom_site'].includes(cle))
    .map(([cle, valeur]) => `<dt>${CHAMPS_GITE[cle]}${CHAMPS_CODES.has(cle) ? ' <small>code</small>' : ''}</dt>
                             <dd>${valeur}</dd>`)
    .join('');

  const accessoires = (p.substances_accessoires || []).length
    ? `<p class="popup__rive">Accessoirement : ${p.substances_accessoires.join(', ')}</p>` : '';

  return `<div class="popup">
      <h3>${p.nom}</h3>
      <p class="popup__facteurs">
        <span>${p.genre === 'mine' ? 'Ancienne exploitation' : 'Indice recensé'}</span>
        ${p.aurifere ? `<span class="popup__fois">·</span><span><b>${p.or_principal
          ? 'or principal' : 'or accessoire'}</b></span>` : ''}
      </p>
      ${p.substance_principale
        ? `<p class="popup__rive">Substance : <b>${p.substance_principale}</b></p>` : ''}
      ${accessoires}
      <dl class="popup__faits">${quantites}${autres}</dl>
      ${Object.keys(champs).some((c) => CHAMPS_CODES.has(c))
        ? `<p class="popup__note">Les champs marqués « code » sont diffusés en valeurs
           numériques sans table de correspondance publiée.</p>` : ''}
    </div>`;
}

/* --------------------------------------------- selection d'une emprise -- */

function activerSelection(actif) {
  document.body.classList.toggle('mode-selection', actif);
  if (actif) {
    carte.dragging.disable();
    carte.doubleClickZoom.disable();
  } else {
    carte.dragging.enable();
    carte.doubleClickZoom.enable();
  }
}

function brancherSelection() {
  const conteneur = carte.getContainer();
  let depart = null;
  let boite = null;

  const positionner = (a, b) => {
    const gauche = Math.min(a.x, b.x);
    const haut = Math.min(a.y, b.y);
    Object.assign(boite.style, {
      left: `${gauche}px`, top: `${haut}px`,
      width: `${Math.abs(a.x - b.x)}px`, height: `${Math.abs(a.y - b.y)}px`,
    });
  };

  conteneur.addEventListener('mousedown', (event) => {
    if (!document.body.classList.contains('mode-selection') || event.button !== 0) return;
    depart = carte.mouseEventToContainerPoint(event);
    boite = document.createElement('div');
    boite.id = 'selection';
    conteneur.appendChild(boite);
    positionner(depart, depart);
    event.preventDefault();
  });

  conteneur.addEventListener('mousemove', (event) => {
    if (!depart || !boite) return;
    positionner(depart, carte.mouseEventToContainerPoint(event));
  });

  const terminer = (event) => {
    if (!depart || !boite) return;
    const fin = carte.mouseEventToContainerPoint(event);
    boite.remove();
    boite = null;

    const trop_petit = Math.abs(fin.x - depart.x) < 12 || Math.abs(fin.y - depart.y) < 12;
    const a = carte.containerPointToLatLng(depart);
    const b = carte.containerPointToLatLng(fin);
    depart = null;
    activerSelection(false);
    if (trop_petit) return;

    retenirEmprise([
      Math.min(a.lng, b.lng), Math.min(a.lat, b.lat),
      Math.max(a.lng, b.lng), Math.max(a.lat, b.lat),
    ]);
  };
  conteneur.addEventListener('mouseup', terminer);
  conteneur.addEventListener('mouseleave', () => {
    if (boite) { boite.remove(); boite = null; depart = null; activerSelection(false); }
  });
}

const SPAN_MAX = 0.35;   // doit rester aligne sur la limite du serveur

function retenirEmprise(emprise) {
  ETAT.emprise = emprise;
  const [minLon, minLat, maxLon, maxLat] = emprise;

  if (ETAT.apercuEmprise) carte.removeLayer(ETAT.apercuEmprise);
  ETAT.apercuEmprise = L.rectangle([[minLat, minLon], [maxLat, maxLon]], {
    color: '#d8b34a', weight: 1.5, dashArray: '5 4', fillOpacity: 0.06,
  }).addTo(carte);

  // Approximation suffisante a ces latitudes pour annoncer un ordre de grandeur.
  const largeurKm = (maxLon - minLon) * 111 * Math.cos((minLat + maxLat) / 2 * Math.PI / 180);
  const hauteurKm = (maxLat - minLat) * 111;
  const trop_grand = (maxLon - minLon) > SPAN_MAX || (maxLat - minLat) > SPAN_MAX;

  document.getElementById('zone-choisie').hidden = false;
  document.getElementById('lancer-analyse').disabled = trop_grand;
  document.getElementById('zone-resume').innerHTML = trop_grand
    ? `<span class="erreur">Zone trop vaste</span> (${largeurKm.toFixed(0)} × ${hauteurKm.toFixed(0)} km).
       Maximum ${SPAN_MAX}° de côté, soit environ 27 km.`
    : `${largeurKm.toFixed(1)} × ${hauteurKm.toFixed(1)} km — comptez environ
       ${estimerDuree(largeurKm * hauteurKm)}.`;
}

function estimerDuree(surfaceKm2) {
  // Le profil altimetrique domine le temps de calcul, et croit avec le lineaire
  // du reseau, lui-meme proportionnel a la surface.
  const minutes = Math.max(1, Math.round(surfaceKm2 / 12));
  return minutes < 2 ? 'une minute' : `${minutes} minutes`;
}

function oublierEmprise() {
  ETAT.emprise = null;
  if (ETAT.apercuEmprise) { carte.removeLayer(ETAT.apercuEmprise); ETAT.apercuEmprise = null; }
  document.getElementById('zone-choisie').hidden = true;
  // Quitter aussi le mode selection : sans cela, renoncer laissait le corps de
  // page en « mode-selection », donc le curseur en croix et la carte
  // non deplacable, sans plus aucun bouton pour en sortir.
  activerSelection(false);
}

/* ------------------------------------------------------- suivi du travail -- */

async function lancerAnalyse() {
  if (!ETAT.emprise) return;
  const corps = {
    emprise: ETAT.emprise,
    longueurTroncon: Number(document.getElementById('finesse').value),
  };

  let reponse;
  try {
    reponse = await fetch('api/analyses', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(corps),
    });
  } catch (erreur) {
    return afficherEchec("Serveur injoignable. L'analyse depuis la carte exige « npm start ».");
  }

  const donnees = await reponse.json().catch(() => ({}));
  if (!reponse.ok) return afficherEchec(donnees.erreur || `Refus du serveur (${reponse.status}).`);

  ETAT.travail = donnees.id;
  document.getElementById('zone-choisie').hidden = true;
  document.getElementById('avancement').hidden = false;
  document.getElementById('tracer-zone').disabled = true;
  document.getElementById('avancement-titre').textContent = 'Analyse en cours…';
  document.getElementById('avancement-journal').textContent = '';
  ETAT.sondage = setInterval(interrogerTravail, 2000);
  interrogerTravail();
}

async function interrogerTravail() {
  if (!ETAT.travail) return;
  let etat;
  try {
    const reponse = await fetch(`api/analyses/${ETAT.travail}`);
    if (!reponse.ok) throw new Error(`suivi indisponible (${reponse.status})`);
    etat = await reponse.json();
  } catch (erreur) {
    return terminerTravail(`Suivi perdu : ${erreur.message}`);
  }

  const journal = document.getElementById('avancement-journal');
  journal.textContent = etat.journal.join('\n');
  journal.scrollTop = journal.scrollHeight;
  document.getElementById('avancement-titre').textContent = `Analyse en cours… ${etat.duree} s`;

  if (etat.etat === 'termine') {
    terminerTravail(null);
    await rafraichirListeJeux(etat.fichier);
    await chargerJeu(etat.fichier).catch(signalerErreur);
    await chargerGites(etat.gites);
    oublierEmprise();
  } else if (etat.etat === 'echec' || etat.etat === 'annule') {
    terminerTravail(etat.etat === 'annule' ? 'Analyse interrompue.' : "L'analyse a echoue, voir le journal.");
  }
}

function terminerTravail(message) {
  clearInterval(ETAT.sondage);
  ETAT.sondage = null;
  ETAT.travail = null;
  document.getElementById('tracer-zone').disabled = false;
  if (message) {
    document.getElementById('avancement-titre').textContent = message;
    document.querySelector('.pulsation').style.animation = 'none';
  } else {
    document.getElementById('avancement').hidden = true;
  }
}

function afficherEchec(message) {
  document.getElementById('zone-resume').innerHTML = `<span class="erreur">${message}</span>`;
}

/* ------------------------------------------------------------ chargement -- */

async function chargerJeu(nom, cadrer = true) {
  const reponse = await fetch(`data/${nom}`);
  if (!reponse.ok) throw new Error(`Impossible de lire data/${nom} (HTTP ${reponse.status})`);
  const donnees = await reponse.json();

  ETAT.donnees = donnees;
  ETAT.criteres = (donnees.metadata && donnees.metadata.criteres) || [];
  ETAT.poidsModele = Object.fromEntries(ETAT.criteres.map((c) => [c.cle, c.poids]));
  ETAT.poids = { ...ETAT.poidsModele };

  if (ETAT.couche) carte.removeLayer(ETAT.couche);
  ETAT.couche = L.geoJSON(donnees, {
    style: (f) => styleTroncon(f.properties.score, f.properties.largeur_estimee_m),
    onEachFeature: (f, couche) => {
      couche.bindPopup(() => contenuPopup(f.properties), { maxWidth: 340 });
      couche.on('mouseover', () => couche.setStyle({ weight: 10, opacity: 1 }));
      couche.on('mouseout', () => couche.setStyle(
        styleTroncon(f.properties._score, f.properties.largeur_estimee_m)));
    },
  }).addTo(carte);

  const meta = donnees.metadata || {};
  document.getElementById('resume-donnees').textContent =
    `${meta.nb_troncons || donnees.features.length} tronçons · ${meta.nb_cibles || 0} cibles au seuil ${meta.seuil_cible ?? '—'}`;

  construireCurseurs();
  recalculer();
  // Au tout premier chargement on NE recadre PAS : le jeu de demonstration
  // ouvrait la carte sur le Limousin, ce qui donne a croire que l'outil y est
  // cantonne. La vue reste sur la France entiere, et c'est la recherche de
  // lieu qui emmene ou l'on veut. Choisir un jeu dans la liste, ou terminer
  // une analyse, recadre en revanche : c'est alors une demande explicite.
  if (cadrer) carte.fitBounds(ETAT.couche.getBounds(), { padding: [40, 40] });

  // Couche de gites associee, par convention de nommage.
  await chargerGites(nom.replace(/\.geojson$/, '-gites.geojson'));
}

/* Un nom de fichier ne dit rien de ce qu'il contient : chaque analyse lancee
 * depuis la carte produit « zone-2026-09-19T14-05-33.geojson », soit une date
 * illisible et aucun lieu. On etiquette donc avec ce que portent les
 * metadonnees -- quand, combien de troncons, combien de cibles. */
function etiquetteDeJeu(jeu) {
  if (jeu.nom.startsWith('demo')) return 'Jeu de démonstration';
  const quand = new Date(jeu.mtime).toLocaleString('fr-FR',
    { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
    .replace(', ', ' à ').replace(':', 'h');
  if (jeu.illisible) return `${quand} · fichier illisible`;
  const bouts = [quand];
  if (jeu.troncons != null) bouts.push(`${jeu.troncons} tronçons`);
  if (jeu.cibles != null) bouts.push(`${jeu.cibles} cibles`);
  return bouts.join(' · ');
}

async function rafraichirListeJeux(selection) {
  const select = document.getElementById('jeu-donnees');
  let jeux = [];
  try {
    const reponse = await fetch('api/jeux');
    ETAT.serveurPresent = reponse.ok;
    if (reponse.ok) jeux = await reponse.json();
  } catch (erreur) {
    console.warn('Index des jeux indisponible, repli sur le fichier de démonstration.', erreur);
  }
  // Repli : la page ouverte sans le serveur Node ne connait que la demo.
  jeux = jeux.map((j) => (typeof j === 'string' ? { nom: j, mtime: Date.now() } : j));
  if (!jeux.length) jeux = [{ nom: 'demo.geojson', mtime: Date.now() }];

  select.innerHTML = jeux.map((j) =>
    `<option value="${j.nom}" title="${j.nom}">${etiquetteDeJeu(j)}</option>`).join('');
  if (selection && jeux.some((j) => j.nom === selection)) select.value = selection;
  majBoutonSuppression();
  return select.value || jeux[0].nom;
}

function majBoutonSuppression() {
  const select = document.getElementById('jeu-donnees');
  // La demonstration est versionnee et sert de repli : elle n'est pas a jeter.
  document.getElementById('supprimer-jeu').hidden =
    !select.value || select.value.startsWith('demo');
  // Emporter suppose le serveur Node : sans lui (page ouverte en fichier), la
  // liste ne connait que la demo et le bouton n'aurait rien a appeler.
  document.getElementById('emporter-jeu').hidden = !select.value || !ETAT.serveurPresent;
  document.getElementById('resume-emporter').hidden = true;
}

/* Le fichier leger pour le telephone, fabrique par le serveur (« orp
 * emporter ») a partir de l'analyse affichee. Pour fusionner plusieurs
 * fenetres voisines, la ligne de commande accepte plusieurs --entree. */
async function emporterJeu() {
  const select = document.getElementById('jeu-donnees');
  const nom = select.value;
  if (!nom) return;
  const etiquette = select.selectedOptions[0] ? select.selectedOptions[0].textContent.trim() : nom;
  const nomZone = window.prompt(
    `Nom de la zone, tel qu'il s'affichera sur le téléphone :\n(analyse « ${etiquette} »)`,
    ETAT.derniereZone || 'Ma zone');
  if (nomZone === null || !nomZone.trim()) return;
  ETAT.derniereZone = nomZone.trim();

  const bouton = document.getElementById('emporter-jeu');
  const resume = document.getElementById('resume-emporter');
  bouton.disabled = true;
  resume.hidden = false;
  resume.textContent = 'Fabrication du fichier…';
  try {
    const reponse = await fetch('api/emporter', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jeux: [nom], nom: nomZone.trim() }),
    });
    const corps = await reponse.json().catch(() => ({}));
    if (!reponse.ok) throw new Error(corps.erreur || `HTTP ${reponse.status}`);
    const poids = corps.octets != null ? ` (${(corps.octets / 1e6).toFixed(2).replace('.', ',')} Mo)` : '';
    resume.innerHTML =
      `<a href="${corps.url}" download="${corps.fichier}"><b>${corps.fichier}</b></a>${poids} — `
      + 'à envoyer au téléphone (AirDrop → « Enregistrer dans Fichiers »), puis à charger '
      + 'dans l’application de terrain, bloc « Zone ».';
  } catch (erreur) {
    resume.innerHTML = `<span class="erreur">${erreur.message}</span>`;
  } finally {
    bouton.disabled = false;
  }
}

async function supprimerJeu() {
  const select = document.getElementById('jeu-donnees');
  const nom = select.value;
  const etiquette = select.selectedOptions[0] ? select.selectedOptions[0].textContent : nom;
  if (!window.confirm(`Supprimer definitivement l'analyse « ${etiquette.trim()} » ?\n\n`
      + `Fichier : ${nom}\nCette action est irreversible ; il faudra relancer`
      + ` l'analyse pour la retrouver.`)) return;
  try {
    const reponse = await fetch(`api/jeux/${encodeURIComponent(nom)}`, { method: 'DELETE' });
    if (!reponse.ok) throw new Error((await reponse.json()).erreur || `HTTP ${reponse.status}`);
  } catch (erreur) {
    signalerErreur(erreur);
    return;
  }
  const suivant = await rafraichirListeJeux();
  await chargerJeu(suivant).catch(signalerErreur);
}

function signalerErreur(erreur) {
  console.error(erreur);
  document.getElementById('resume-donnees').innerHTML =
    `<span class="erreur">${erreur.message}</span><br>Lancez d'abord une analyse
     (<code>orpailleur analyser --bbox …</code>) ou le jeu de démonstration
     (<code>python tests/demo_synthetique.py</code>).`;
}

/* -------------------------------------------------------------- demarrage -- */

async function demarrer() {
  remplirSelecteursFonds();
  appliquerFond(document.getElementById('fond-principal'), 'fondPrincipal');
  brancherPoignee();
  brancherRecherche();

  document.getElementById('fond-principal').addEventListener('change', (e) =>
    appliquerFond(e.target, 'fondPrincipal'));
  document.getElementById('fond-compare').addEventListener('change', (e) => {
    appliquerFond(e.target, 'fondCompare');
    majPoignee();
  });
  document.getElementById('active-comparateur').addEventListener('change', (e) =>
    activerComparateur(e.target.checked));

  const seuil = document.getElementById('seuil');
  seuil.addEventListener('input', () => {
    ETAT.seuil = Number(seuil.value);
    document.getElementById('valeur-seuil').textContent = ETAT.seuil.toFixed(2).replace('.', ',');
    rafraichirCarte();
    rafraichirListe();
  });

  document.getElementById('reinit-poids').addEventListener('click', () => {
    ETAT.poids = { ...ETAT.poidsModele };
    construireCurseurs();
    recalculer();
  });

  // Echap : sortir du mode selection sans avoir a viser le bouton « Annuler ».
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (document.body.classList.contains('mode-selection')
        || !document.getElementById('zone-choisie').hidden) {
      document.getElementById('annuler-zone').click();
    }
  });

  document.getElementById('bascule-panneaux').addEventListener('click', () => {
    document.body.classList.toggle('panneaux-masques');
    setTimeout(() => { carte.invalidateSize(); majPoignee(); }, 220);
  });

  brancherSelection();

  document.getElementById('tracer-zone').addEventListener('click', () => {
    oublierEmprise();
    activerSelection(true);
  });
  document.getElementById('annuler-zone').addEventListener('click', oublierEmprise);
  document.getElementById('lancer-analyse').addEventListener('click', lancerAnalyse);
  document.getElementById('interrompre').addEventListener('click', async () => {
    if (ETAT.travail) await fetch(`api/analyses/${ETAT.travail}`, { method: 'DELETE' }).catch(() => {});
  });

  const finesse = document.getElementById('finesse');
  finesse.addEventListener('input', () => {
    document.getElementById('valeur-finesse').textContent = `${finesse.value} m`;
  });

  document.getElementById('afficher-gites').addEventListener('change', (e) => {
    if (!ETAT.gites) return;
    if (e.target.checked) ETAT.gites.addTo(carte);
    else carte.removeLayer(ETAT.gites);
  });

  const select = document.getElementById('jeu-donnees');
  select.addEventListener('change', () => {
    majBoutonSuppression();
    chargerJeu(select.value).catch(signalerErreur);
  });
  document.getElementById('supprimer-jeu').addEventListener('click', supprimerJeu);
  document.getElementById('emporter-jeu').addEventListener('click', emporterJeu);

  const premier = await rafraichirListeJeux();
  await chargerJeu(premier, false).catch(signalerErreur);
}

demarrer();
