/* Serveur local de la carte de ciblage.
 *
 * Ne sert que le repertoire front/ : les fichiers GeoJSON produits par le
 * pipeline Python sont deposes dans front/data/ et listes par /api/jeux.
 */
'use strict';

const express = require('express');
const fs = require('fs');
const path = require('path');

const PORT = process.env.PORT || 8080;
const RACINE_FRONT = path.join(__dirname, '..', 'front');
const DOSSIER_DONNEES = path.join(RACINE_FRONT, 'data');

const app = express();

// express.static resout les chemins a l'interieur de la racine et rejette
// toute remontee ("../"), contrairement a une concatenation manuelle.
app.use(express.static(RACINE_FRONT, { extensions: ['html'] }));

/* Liste des jeux de donnees disponibles, le plus recent d'abord. */
app.get('/api/jeux', (req, res) => {
  fs.readdir(DOSSIER_DONNEES, (erreur, fichiers) => {
    if (erreur) {
      if (erreur.code === 'ENOENT') return res.json([]);
      console.error('Lecture de front/data impossible :', erreur.message);
      return res.status(500).json({ erreur: 'dossier de donnees illisible' });
    }
    const jeux = fichiers
      .filter((nom) => nom.endsWith('.geojson'))
      .map((nom) => ({ nom, mtime: fs.statSync(path.join(DOSSIER_DONNEES, nom)).mtimeMs }))
      .sort((a, b) => b.mtime - a.mtime)
      .map((entree) => entree.nom);
    res.json(jeux);
  });
});

app.get('/api/sante', (req, res) => res.json({ statut: 'ok', donnees: DOSSIER_DONNEES }));

app.use((req, res) => res.status(404).send('Ressource introuvable.'));

app.listen(PORT, () => {
  console.log(`Orpailleur — carte disponible sur http://localhost:${PORT}`);
  if (!fs.existsSync(DOSSIER_DONNEES) || !fs.readdirSync(DOSSIER_DONNEES).some((f) => f.endsWith('.geojson'))) {
    console.log("Aucun jeu de donnees dans front/data/. Lancez d'abord :");
    console.log('  python tests/demo_synthetique.py        (jeu de demonstration)');
    console.log('  orpailleur analyser --bbox 1.14,45.44,1.27,45.52   (analyse reelle)');
  }
});
