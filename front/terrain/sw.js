/* Mise en cache de l'application de terrain, pour qu'elle s'ouvre sans reseau.
 *
 * La page est un fichier unique, sans dependance : le cache se resume donc a
 * deux entrees. Strategie reseau d'abord, cache en secours -- une mise a jour
 * arrive des qu'il y a du signal, et l'absence de signal n'empeche rien.
 *
 * Les donnees (zone emportee, releves) ne passent pas par ici : elles vivent
 * dans IndexedDB et le stockage local de la page, qui n'ont jamais besoin du
 * reseau. Les zones publiees a cote de l'application (zones/), s'il y en a,
 * sont mises en cache a la premiere lecture comme le reste.
 *
 * Le nom du cache change a chaque refonte : l'activation efface l'ancien.
 */
'use strict';

const CACHE = 'orpailleur-terrain-v2';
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
        if (reponse.ok) {
          const copie = reponse.clone();
          caches.open(CACHE).then((c) => c.put(ev.request, copie)).catch(() => {});
        }
        return reponse;
      })
      .catch(() => caches.match(ev.request).then((r) => r || caches.match('./index.html'))));
});
