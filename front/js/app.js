/* Orpailleur — carte de ciblage.
 *
 * Le fichier GeoJSON produit par le pipeline porte, pour chaque troncon, ses
 * sous-scores a plat (s_*). La carte peut donc rejouer la ponderation en local,
 * sans aller-retour serveur : deplacer un curseur reclasse instantanement tout
 * le reseau, ce qui permet de tester une hypothese de prospection en direct.
 */
'use strict';

const ETAT = {
  donnees: null,       // FeatureCollection chargee
  criteres: [],        // [{cle, libelle, poids}]
  poids: {},           // ponderation courante
  poidsModele: {},     // ponderation d'origine, pour le bouton de remise a zero
  seuil: 0,
  couche: null,        // L.geoJSON des troncons
  fondPrincipal: null,
  fondCompare: null,
  positionPoignee: 0.5,
};

/* ------------------------------------------------------------------ carte -- */

const carte = L.map('carte', { zoomControl: true, preferCanvas: true })
  .setView([45.85, 1.25], 9);
L.control.scale({ imperial: false }).addTo(carte);

function appliquerFond(select, cible) {
  const def = FONDS.find((f) => f.id === select.value) || FONDS[0];
  if (ETAT[cible]) carte.removeLayer(ETAT[cible]);
  ETAT[cible] = creerFond(def);
  ETAT[cible].addTo(carte);
  if (cible === 'fondPrincipal') ETAT[cible].bringToBack();
  if (ETAT.couche) ETAT.couche.bringToFront();
  return def;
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
  poignee.style.left = `${x}px`;
  // Le fond de comparaison n'est visible qu'a droite de la poignee.
  ETAT.fondCompare.getContainer().style.clipPath = `inset(0 0 0 ${x}px)`;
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
}

function brancherPoignee() {
  const poignee = document.getElementById('poignee');
  let actif = false;

  const deplacer = (event) => {
    if (!actif) return;
    const x = (event.touches ? event.touches[0].clientX : event.clientX);
    ETAT.positionPoignee = Math.min(0.98, Math.max(0.02, x / carte.getSize().x));
    majPoignee();
  };

  poignee.addEventListener('mousedown', () => { actif = true; carte.dragging.disable(); });
  poignee.addEventListener('touchstart', () => { actif = true; carte.dragging.disable(); }, { passive: true });
  document.addEventListener('mousemove', deplacer);
  document.addEventListener('touchmove', deplacer, { passive: true });
  const relacher = () => { actif = false; carte.dragging.enable(); };
  document.addEventListener('mouseup', relacher);
  document.addEventListener('touchend', relacher);

  carte.on('move zoomend resize', majPoignee);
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

function styleTroncon(score) {
  return {
    color: couleurScore(score),
    weight: 2 + score * 6,
    opacity: 0.35 + score * 0.6,
    lineCap: 'round',
  };
}

/* ---------------------------------------------------------------- scoring -- */

function scoreRejoue(props) {
  // Renormalisation sur les seuls criteres actifs : mettre un poids a zero doit
  // redistribuer son influence, pas ecraser le score global.
  let somme = 0;
  let total = 0;
  for (const critere of ETAT.criteres) {
    const poids = ETAT.poids[critere.cle] || 0;
    if (poids <= 0) continue;
    somme += (props[`s_${critere.cle}`] || 0) * poids;
    total += poids;
  }
  return total > 0 ? somme / total : 0;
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
    couche.setStyle(visible ? styleTroncon(score) : { opacity: 0, weight: 0 });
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
      <p class="popup__rive">Rive à prospecter : <b>${props.intrados}</b></p>
      ${props.indice_amont ? `<p class="popup__indice">
          Indice en amont : <b>${props.indice_amont}</b>${props.indice_amont_km != null ? ` — ${props.indice_amont_km} km` : ''}
          ${props.indice_amont_detail ? `<br><span class="popup__detail">${props.indice_amont_detail}</span>` : ''}
        </p>` : ''}
      <table class="popup__criteres">${lignes}</table>
      <dl class="popup__faits">
        <dt>Sinuosité</dt><dd>${nombre(props.sinuosite, '', 2)}</dd>
        <dt>Pente locale</dt><dd>${props.pente_locale === null ? '—' : nombre(props.pente_locale * 100, ' %')}</dd>
        <dt>Pente amont</dt><dd>${props.pente_amont === null ? '—' : nombre(props.pente_amont * 100, ' %')}</dd>
        <dt>Largeur estimée</dt><dd>${nombre(props.largeur_estimee_m, ' m', 1)}</dd>
        <dt>Chevelu amont</dt><dd>${nombre(props.chevelu_amont_km, ' km', 2)}</dd>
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

  liste.innerHTML = meilleurs.map((f, i) => {
    const p = f.properties;
    return `<li data-id="${p.id}">
        <span class="rang">${i + 1}</span>
        <span class="pastille" style="background:${couleurScore(p._score)}"></span>
        <span class="corps">
          <b>${p.nom}</b>
          <em>${p._score.toFixed(3).replace('.', ',')} · ${p.intrados}</em>
        </span>
      </li>`;
  }).join('') || '<li class="vide">Aucun tronçon au-dessus du seuil.</li>';

  liste.querySelectorAll('li[data-id]').forEach((element) => {
    element.addEventListener('click', () => {
      const id = Number(element.dataset.id);
      ETAT.couche.eachLayer((couche) => {
        if (couche.feature.properties.id === id) {
          carte.fitBounds(couche.getBounds(), { maxZoom: 16, padding: [80, 80] });
          couche.openPopup();
        }
      });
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

/* ------------------------------------------------------------ chargement -- */

async function chargerJeu(nom) {
  const reponse = await fetch(`data/${nom}`);
  if (!reponse.ok) throw new Error(`Impossible de lire data/${nom} (HTTP ${reponse.status})`);
  const donnees = await reponse.json();

  ETAT.donnees = donnees;
  ETAT.criteres = (donnees.metadata && donnees.metadata.criteres) || [];
  ETAT.poidsModele = Object.fromEntries(ETAT.criteres.map((c) => [c.cle, c.poids]));
  ETAT.poids = { ...ETAT.poidsModele };

  if (ETAT.couche) carte.removeLayer(ETAT.couche);
  ETAT.couche = L.geoJSON(donnees, {
    style: (f) => styleTroncon(f.properties.score),
    onEachFeature: (f, couche) => {
      couche.bindPopup(() => contenuPopup(f.properties), { maxWidth: 340 });
      couche.on('mouseover', () => couche.setStyle({ weight: 10, opacity: 1 }));
      couche.on('mouseout', () => couche.setStyle(styleTroncon(f.properties._score)));
    },
  }).addTo(carte);

  const meta = donnees.metadata || {};
  document.getElementById('resume-donnees').textContent =
    `${meta.nb_troncons || donnees.features.length} tronçons · ${meta.nb_cibles || 0} cibles au seuil ${meta.seuil_cible ?? '—'}`;

  construireCurseurs();
  recalculer();
  carte.fitBounds(ETAT.couche.getBounds(), { padding: [40, 40] });
}

async function listerJeux() {
  const select = document.getElementById('jeu-donnees');
  let fichiers = [];
  try {
    const reponse = await fetch('api/jeux');
    if (reponse.ok) fichiers = await reponse.json();
  } catch (erreur) {
    console.warn('Index des jeux indisponible, repli sur le fichier de démonstration.', erreur);
  }
  if (!fichiers.length) fichiers = ['demo.geojson'];

  select.innerHTML = fichiers.map((f) => `<option value="${f}">${f}</option>`).join('');
  select.addEventListener('change', () => chargerJeu(select.value).catch(signalerErreur));
  return fichiers[0];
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

  document.getElementById('bascule-panneaux').addEventListener('click', () => {
    document.body.classList.toggle('panneaux-masques');
    setTimeout(() => { carte.invalidateSize(); majPoignee(); }, 220);
  });

  const premier = await listerJeux();
  await chargerJeu(premier).catch(signalerErreur);
}

demarrer();
