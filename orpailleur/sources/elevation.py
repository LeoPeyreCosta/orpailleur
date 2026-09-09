"""Profils altimetriques via l'API de calcul altimetrique de la Geoplateforme.

Plutot que de telecharger des dalles de MNT (plusieurs Go pour un departement),
on interroge le service RGE ALTI point par point le long du trace. C'est
suffisant pour un profil en long et des sections en travers, et cela evite
toute dependance a GDAL.
"""

from __future__ import annotations

import logging
import time
from typing import Sequence

import requests

from ..geo import reproject, transformer

log = logging.getLogger(__name__)


class ElevationClient:
    def __init__(self, cfg):
        conf = cfg.section("sources.elevation")
        self.url = conf["url"]
        self.resource = conf.get("resource", "ign_rge_alti_wld")
        self.chunk = int(conf.get("max_points_per_request", 190))
        self.pause = float(conf.get("request_pause_s", 0.2))
        self.nodata = float(conf.get("nodata_value", -99999.0))
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "orpailleur/0.1"
        self._cache: dict[tuple[float, float], float | None] = {}
        # Les incidents sont comptes plutot que journalises un par un : sur un
        # reseau de plusieurs milliers de troncons, un avertissement par lot
        # noierait la sortie sans rien apprendre de plus.
        self.lots_en_echec = 0
        self.lots_total = 0
        self.points_manquants = 0

    def bilan(self) -> str:
        """Resume des incidents, a journaliser une fois l'acquisition terminee."""
        if not self.lots_en_echec:
            return f"Altimetrie : {self.lots_total} lots, aucun incident."
        return (f"Altimetrie : {self.lots_en_echec}/{self.lots_total} lots en echec, "
                f"{self.points_manquants} points sans altitude.")

    def elevations(self, points_wgs84: Sequence[tuple[float, float]]) -> list[float | None]:
        """Altitudes (m) pour une liste de (lon, lat). None si hors couverture."""
        if not points_wgs84:
            return []

        keys = [(round(lon, 6), round(lat, 6)) for lon, lat in points_wgs84]
        todo = [k for k in dict.fromkeys(keys) if k not in self._cache]

        for i in range(0, len(todo), self.chunk):
            batch = todo[i:i + self.chunk]
            for key, z in zip(batch, self._request(batch)):
                self._cache[key] = z
            if self.pause and i + self.chunk < len(todo):
                time.sleep(self.pause)

        return [self._cache.get(k) for k in keys]

    def _request(self, batch: Sequence[tuple[float, float]]) -> list[float | None]:
        params = {
            "lon": "|".join(f"{lon:.6f}" for lon, _ in batch),
            "lat": "|".join(f"{lat:.6f}" for _, lat in batch),
            "resource": self.resource,
            "delimiter": "|",
            "indent": "false",
            "measures": "false",
            "zonly": "true",
        }
        self.lots_total += 1
        try:
            payload = self._appel(params)
        except (requests.RequestException, ValueError) as exc:
            self.lots_en_echec += 1
            self.points_manquants += len(batch)
            if self.lots_en_echec == 1:  # detailler le premier, compter les suivants
                log.warning("Service altimetrique : premier lot en echec (%s).", str(exc)[:200])
            return [None] * len(batch)

        values = payload.get("elevations") or []
        # Le service renvoie soit une liste de nombres (zonly), soit d'objets.
        out: list[float | None] = []
        for item in values:
            z = item.get("z") if isinstance(item, dict) else item
            try:
                z = float(z)
            except (TypeError, ValueError):
                out.append(None)
                continue
            out.append(None if z <= self.nodata + 1 else z)

        if len(out) != len(batch):
            # Un ecart de taille signifie que la correspondance point<->altitude
            # n'est plus garantie. Tronquer produirait des altitudes decalees,
            # donc des pentes fausses : on prefere declarer le lot inconnu.
            self.lots_en_echec += 1
            self.points_manquants += len(batch)
            if self.lots_en_echec == 1:
                log.warning("Reponse altimetrique de taille inattendue (%d pour %d points) : "
                            "lot ignore pour ne pas decaler le profil.", len(out), len(batch))
            return [None] * len(batch)
        return out

    def _appel(self, params: dict) -> dict:
        """Un appel, avec une seconde tentative en cas d'incident passager.

        Une analyse un peu large enchaine des centaines de lots ; un unique
        incident reseau ou une limitation momentanee ne doit pas creuser un
        trou definitif dans le profil.
        """
        for tentative in (1, 2):
            try:
                response = self.session.get(self.url, params=params, timeout=90)
                response.raise_for_status()
                return response.json()
            except (requests.RequestException, ValueError):
                if tentative == 2:
                    raise
                time.sleep(1.0)
        return {}

    def profile_along(self, line_projected, projected_crs: str, step_m: float):
        """Echantillonne une ligne projetee et retourne (distances, altitudes)."""
        length = line_projected.length
        if length <= 0:
            return [], []
        n = max(2, int(length // step_m) + 1)
        distances = [length * i / (n - 1) for i in range(n)]
        pts = [line_projected.interpolate(d) for d in distances]

        tr = transformer(projected_crs, "EPSG:4326")
        wgs = [tr.transform(p.x, p.y) for p in pts]
        return distances, self.elevations(wgs)
