"""Chargement et acces a la configuration."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "sources.yml"


class Config:
    """Acces par chemin pointe a la configuration YAML.

    >>> cfg.get("segmentation.segment_length_m", 200)
    200
    """

    def __init__(self, data: dict[str, Any]):
        self._data = data

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        path = Path(path) if path else DEFAULT_CONFIG_PATH
        with open(path, "r", encoding="utf-8") as fh:
            return cls(yaml.safe_load(fh) or {})

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for key in dotted.split("."):
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    def section(self, dotted: str) -> dict[str, Any]:
        return copy.deepcopy(self.get(dotted, {}) or {})

    @property
    def weights(self) -> dict[str, float]:
        """Poids du modele, normalises pour sommer a 1."""
        raw = {k: float(v) for k, v in (self.get("scoring.weights", {}) or {}).items()}
        total = sum(raw.values())
        if total <= 0:
            raise ValueError("La somme des poids de scoring doit etre strictement positive.")
        return {k: v / total for k, v in raw.items()}
