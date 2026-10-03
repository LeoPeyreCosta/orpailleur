/* Serveur local de la carte de ciblage.
 *
 * Sert front/ et pilote les analyses lancees depuis la carte. L'analyse etant
 * un processus long (minutes), elle est traitee comme un travail asynchrone :
 * la carte demarre le travail, puis interroge son avancement.
 */
'use strict';

const { spawn } = require('child_process');
const crypto = require('crypto');
const express = require('express');
const fs = require('fs');
const path = require('path');

const PORT = process.env.PORT || 8080;
const RACINE_PROJET = path.join(__dirname, '..');
const RACINE_FRONT = path.join(RACINE_PROJET, 'front');
const DOSSIER_DONNEES = path.join(RACINE_FRONT, 'data');

// Emprise maximale acceptee. Au-dela, l'analyse dure des dizaines de minutes
// et sature le service altimetrique : mieux vaut refuser que laisser croire.
const SPAN_MAX_DEG = 0.35;
const TRAVAUX_SIMULTANES_MAX = 1;

const travaux = new Map();

const app = express();
app.use(express.json({ limit: '16kb' }));
app.use(express.static(RACINE_FRONT, { extensions: ['html'] }));

/* ------------------------------------------------------------ interpreteur */

/** Interpreteur Python : l'environnement virtuel du projet s'il existe. */
function interpreteurPython() {
  if (process.env.ORPAILLEUR_PYTHON) return process.env.ORPAILLEUR_PYTHON;
  const candidats = [
    path.join(RACINE_PROJET, '.venv', 'bin', 'python'),
    path.join(RACINE_PROJET, '.venv', 'Scripts', 'python.exe'),
    path.join(RACINE_PROJET, 'venv', 'bin', 'python'),
  ];
  return candidats.find((c) => fs.existsSync(c)) || 'python3';
}

/* -------------------------------------------------------------- validation */

/**
 * Valide une emprise venue du client.
 *
 * Ces valeurs deviennent des arguments d'un processus : elles sont converties
 * en nombres finis et re-serialisees par nos soins. Aucune chaine du client
 * n'atteint la ligne de commande, et l'appel passe par spawn avec un tableau
 * d'arguments, jamais par un shell.
 */
function validerEmprise(brut) {
  if (!Array.isArray(brut) || brut.length !== 4) {
    return { erreur: "L'emprise doit compter quatre valeurs." };
  }
  const v = brut.map(Number);
  if (v.some((n) => !Number.isFinite(n))) {
    return { erreur: "L'emprise contient une valeur non numerique." };
  }
  const [minLon, minLat, maxLon, maxLat] = v;
  if (minLon >= maxLon || minLat >= maxLat) {
    return { erreur: 'Coin minimum superieur au coin maximum.' };
  }
  if (minLon < -180 || maxLon > 180 || minLat < -90 || maxLat > 90) {
    return { erreur: 'Coordonnees hors des bornes geographiques.' };
  }
  if (maxLon - minLon > SPAN_MAX_DEG || maxLat - minLat > SPAN_MAX_DEG) {
    return { erreur: `Emprise trop vaste (maximum ${SPAN_MAX_DEG} degre de cote).` };
  }
  return { emprise: v.map((n) => n.toFixed(5)).join(',') };
}

/** Nom de fichier sur : uniquement ce que nous fabriquons. */
function nomDeSortie() {
  const t = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  return `zone-${t}.geojson`;
}

/* ------------------------------------------------------------- travaux */

app.post('/api/analyses', (req, res) => {
  const enCours = [...travaux.values()].filter((t) => t.etat === 'en_cours').length;
  if (enCours >= TRAVAUX_SIMULTANES_MAX) {
    return res.status(429).json({ erreur: 'Une analyse est deja en cours.' });
  }

  const { emprise, erreur } = validerEmprise(req.body && req.body.emprise);
  if (erreur) return res.status(400).json({ erreur });

  const fichier = nomDeSortie();
  const sortie = path.join(DOSSIER_DONNEES, fichier);
  const args = ['-m', 'orpailleur.cli', 'analyser', '--bbox', emprise, '--sortie', sortie];
  if (req.body && req.body.longueurTroncon) {
    const l = Number(req.body.longueurTroncon);
    if (Number.isFinite(l) && l >= 50 && l <= 2000) args.push('--longueur-troncon', String(l));
  }

  fs.mkdirSync(DOSSIER_DONNEES, { recursive: true });
  const id = crypto.randomUUID();
  const travail = {
    id, etat: 'en_cours', emprise, fichier,
    journal: [`Analyse de l'emprise ${emprise}`],
    demarre: Date.now(),
  };
  travaux.set(id, travail);

  const proc = spawn(interpreteurPython(), args, {
    cwd: RACINE_PROJET,
    env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
  travail.proc = proc;

  const consigner = (donnees) => {
    for (const ligne of donnees.toString().split('\n')) {
      const propre = ligne.trim();
      // Le journal Python passe par stderr : on ne garde que l'utile.
      if (propre && !propre.startsWith('  warnings.warn')) {
        travail.journal.push(propre);
        if (travail.journal.length > 400) travail.journal.shift();
      }
    }
  };
  proc.stdout.on('data', consigner);
  proc.stderr.on('data', consigner);

  proc.on('error', (err) => {
    travail.etat = 'echec';
    travail.journal.push(`Lancement impossible : ${err.message}`);
    travail.journal.push(`Interpreteur essaye : ${interpreteurPython()}`);
  });

  proc.on('close', (code) => {
    travail.etat = code === 0 && fs.existsSync(sortie) ? 'termine' : 'echec';
    travail.duree = Math.round((Date.now() - travail.demarre) / 1000);
    if (travail.etat === 'termine') {
      travail.gites = fs.existsSync(sortie.replace(/\.geojson$/, '-gites.geojson'))
        ? fichier.replace(/\.geojson$/, '-gites.geojson') : null;
      travail.journal.push(`Termine en ${travail.duree} s.`);
    } else {
      travail.journal.push(`Echec (code ${code}).`);
    }
    delete travail.proc;
  });

  res.status(202).json({ id, fichier });
});

app.get('/api/analyses/:id', (req, res) => {
  const travail = travaux.get(req.params.id);
  if (!travail) return res.status(404).json({ erreur: 'Travail inconnu.' });
  res.json({
    id: travail.id,
    etat: travail.etat,
    fichier: travail.fichier,
    gites: travail.gites || null,
    duree: travail.duree || Math.round((Date.now() - travail.demarre) / 1000),
    journal: travail.journal.slice(-14),
  });
});

app.delete('/api/analyses/:id', (req, res) => {
  const travail = travaux.get(req.params.id);
  if (!travail) return res.status(404).json({ erreur: 'Travail inconnu.' });
  if (travail.proc) {
    travail.proc.kill('SIGTERM');
    travail.etat = 'annule';
    travail.journal.push('Analyse interrompue.');
  }
  res.json({ etat: travail.etat });
});

/* -------------------------------------------------------------- donnees */

/* Nom de jeu accepte : uniquement la forme que nous fabriquons, sans le
 * moindre separateur de chemin. Ces noms viennent du client. */
const NOM_JEU = /^[A-Za-z0-9][A-Za-z0-9._-]*\.geojson$/;

function cheminDeJeu(nom) {
  if (!NOM_JEU.test(nom) || nom.includes('..')) return null;
  const chemin = path.resolve(DOSSIER_DONNEES, nom);
  // Ceinture et bretelles : le chemin resolu doit rester dans le dossier.
  return chemin.startsWith(path.resolve(DOSSIER_DONNEES) + path.sep) ? chemin : null;
}

/** Resume d'un jeu, lu dans ses metadonnees. */
function resumeDeJeu(nom) {
  const chemin = path.join(DOSSIER_DONNEES, nom);
  const stat = fs.statSync(chemin);
  const resume = { nom, mtime: stat.mtimeMs, octets: stat.size };
  // Le nom de fichier ne dit rien de ce qu'il contient : « zone-2026-09-19T
  // 14-05-33.geojson » est une date illisible et pas un lieu. Les
  // metadonnees, elles, portent le compte de troncons, de cibles et
  // l'emprise. Un fichier illisible ne doit pas faire echouer la liste
  // entiere : on rend alors le seul nom.
  try {
    if (stat.size < 80 * 1024 * 1024) {
      const meta = JSON.parse(fs.readFileSync(chemin, 'utf8')).metadata || {};
      resume.troncons = meta.nb_troncons;
      resume.cibles = meta.nb_cibles;
      resume.emprise = meta.emprise;
      resume.code = meta.code;
    }
  } catch (erreur) {
    resume.illisible = true;
  }
  return resume;
}

app.get('/api/jeux', (req, res) => {
  fs.readdir(DOSSIER_DONNEES, (erreur, fichiers) => {
    if (erreur) {
      if (erreur.code === 'ENOENT') return res.json([]);
      console.error('Lecture de front/data impossible :', erreur.message);
      return res.status(500).json({ erreur: 'dossier de donnees illisible' });
    }
    const jeux = fichiers
      .filter((nom) => nom.endsWith('.geojson') && !nom.endsWith('-gites.geojson'))
      .map(resumeDeJeu)
      .sort((a, b) => b.mtime - a.mtime);
    res.json(jeux);
  });
});

/* Suppression d'une analyse.
 *
 * Sans elle, chaque analyse lancee depuis la carte laisse un fichier de
 * plusieurs megaoctets pour toujours, et la liste devient inutilisable au bout
 * de quelques semaines. Le jeu de demonstration est protege : il est versionne
 * et sert de repli quand le dossier est vide.
 */
app.delete('/api/jeux/:nom', (req, res) => {
  const nom = req.params.nom;
  if (nom.startsWith('demo')) {
    return res.status(403).json({ erreur: 'le jeu de demonstration est protege' });
  }
  const chemin = cheminDeJeu(nom);
  if (!chemin) return res.status(400).json({ erreur: 'nom de jeu invalide' });
  if (!fs.existsSync(chemin)) return res.status(404).json({ erreur: 'jeu introuvable' });
  try {
    fs.unlinkSync(chemin);
    const gites = chemin.replace(/\.geojson$/, '-gites.geojson');
    if (fs.existsSync(gites)) fs.unlinkSync(gites);
  } catch (erreur) {
    return res.status(500).json({ erreur: erreur.message });
  }
  res.json({ supprime: nom });
});

/* Emporter une analyse sur le telephone.
 *
 * Fabrique, par « orp emporter », le fichier leger que l'application de
 * terrain charge, et le depose dans front/terrain/zones/ d'ou il se telecharge
 * (le dossier est ignore par git : il ne part jamais avec le site publie).
 *
 * Les noms de jeux passent par cheminDeJeu, comme pour la suppression. Le nom
 * de zone, libre, n'atteint que l'argument --nom par spawn, jamais un shell ;
 * le nom du FICHIER en est derive ici, en caracteres surs.
 */
const DOSSIER_ZONES = path.join(RACINE_FRONT, 'terrain', 'zones');

function nomDeFichierZone(nom) {
  const simple = nom.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
  return (simple || 'zone') + '.json';
}

app.post('/api/emporter', (req, res) => {
  const { jeux, nom } = req.body || {};
  if (!Array.isArray(jeux) || !jeux.length || jeux.length > 12) {
    return res.status(400).json({ erreur: 'choisissez une a douze analyses' });
  }
  const chemins = jeux.map((j) => (typeof j === 'string' ? cheminDeJeu(j) : null));
  if (chemins.some((c) => !c)) return res.status(400).json({ erreur: 'nom de jeu invalide' });
  if (chemins.some((c) => !fs.existsSync(c))) return res.status(404).json({ erreur: 'analyse introuvable' });

  const nomZone = typeof nom === 'string' ? nom.trim().slice(0, 60) : '';
  if (!nomZone || /[\u0000-\u001f]/.test(nomZone)) {
    return res.status(400).json({ erreur: 'donnez un nom a la zone' });
  }
  const fichier = nomDeFichierZone(nomZone);
  const sortie = path.join(DOSSIER_ZONES, fichier);
  fs.mkdirSync(DOSSIER_ZONES, { recursive: true });

  const args = ['-m', 'orpailleur.cli', 'emporter', '--nom', nomZone, '--sortie', sortie];
  for (const chemin of chemins) args.push('--entree', chemin);

  let journal = '';
  const proc = spawn(interpreteurPython(), args, {
    cwd: RACINE_PROJET,
    env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
  proc.stdout.on('data', (d) => { journal += d.toString(); });
  proc.stderr.on('data', (d) => { journal += d.toString(); });
  proc.on('error', (erreur) => {
    if (!res.headersSent) res.status(500).json({ erreur: `interpreteur Python introuvable : ${erreur.message}` });
  });
  proc.on('close', (code) => {
    if (res.headersSent) return;
    if (code !== 0) {
      const lignes = journal.trim().split('\n');
      return res.status(500).json({ erreur: lignes[lignes.length - 1] || `code de sortie ${code}`, journal });
    }
    let octets = null;
    try { octets = fs.statSync(sortie).size; } catch (erreur) { /* le resume s'en passe */ }
    res.json({ fichier, url: `terrain/zones/${fichier}`, octets, journal: journal.trim() });
  });
});

app.get('/api/sante', (req, res) => res.json({
  statut: 'ok', python: interpreteurPython(), donnees: DOSSIER_DONNEES,
}));

app.use((req, res) => res.status(404).send('Ressource introuvable.'));

app.listen(PORT, () => {
  console.log(`Orpailleur — carte disponible sur http://localhost:${PORT}`);
  console.log(`Interpreteur Python : ${interpreteurPython()}`);
  if (!fs.existsSync(DOSSIER_DONNEES) || !fs.readdirSync(DOSSIER_DONNEES).some((f) => f.endsWith('.geojson'))) {
    console.log("Aucun jeu de donnees. Tracez une zone sur la carte, ou lancez :");
    console.log('  python tests/demo_synthetique.py');
  }
});
