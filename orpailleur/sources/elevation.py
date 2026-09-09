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
        try:
            response = self.session.get(self.url, params=params, timeout=90)
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            log.warning("Service altimetrique indisponible sur ce lot (%s) : altitudes manquantes.", exc)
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
            log.warning("Reponse altimetrique de taille inattendue (%d vs %d).", len(out), len(batch))
            out = (out + [None] * len(batch))[:len(batch)]
        return out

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
