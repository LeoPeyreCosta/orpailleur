/* Mise en cache du carnet de terrain, pour qu'il s'ouvre sans reseau.
 *
 * La page est un fichier unique, sans dependance : le cache se resume donc a
 * deux entrees. Strategie reseau d'abord, cache en secours -- une mise a jour
 * arrive des qu'il y a du signal, et l'absence de signal n'empeche rien.
 *
 * Les donnees (zone analysee, releves) ne passent pas par ici : elles vivent
 * dans le stockage local de la page, qui n'a jamais besoin du reseau.
 */
'use strict';

const CACHE = 'orpailleur-terrain-v1';
const ESSENTIELS = ['./', './index.html'];

self.addEventListener('install', (ev) => {
  ev.waitUntil(caches.open(CACHE).then((c) => c.addAll(ESSENTIELS)));
  self.skipWaiting();
});

self.addEventListener('activate', (ev) => {
  ev.waitUntil(
    caches.keys()
      .then((cles) => Promise.all(cles.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (ev) => {
  if (ev.request.method !== 'GET') return;
  ev.respondWith(
    fetch(ev.request)
      .then((reponse) => {
        const copie = reponse.clone();
        caches.open(CACHE).then((c) => c.put(ev.request, copie)).catch(() => {});
        return reponse;
      })
      .catch(() => caches.match(ev.request).then((r) => r || caches.match('./index.html'))));
});
