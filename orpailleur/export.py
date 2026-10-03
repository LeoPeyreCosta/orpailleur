"""Export des troncons scores vers GeoJSON, consommable par la carte."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from . import version_du_code
from .geo import feature, reproject, write_geojson
from .scoring.model import CRITERIA, LABELS

log = logging.getLogger(__name__)

# Etiquette d'AFFICHAGE d'un troncon que la BD TOPO ne nomme pas. C'est une
# etiquette, pas un nom : tout consommateur qui la relit doit la retraduire en
# absence de nom. Le rejeu ne le faisait pas, et le repli par la distance --
# reserve aux troncons sans nom -- ne pouvait donc plus jamais se declencher :
# trois temoins rattaches par la passe complete disparaissaient du rejeu.
SANS_NOM = "cours d'eau sans nom"


def segments_to_features(segments, projected_crs: str, geographic_crs: str = "EPSG:4326"):
    features = []
    for seg in segments:
        metrics = seg.metrics
        scores = metrics.get("scores", {})
        props: dict[str, Any] = {
            "id": seg.index,
            "brin": seg.chain_id,
            "nom": seg.props.get("nom") or SANS_NOM,
            "source_donnees": seg.props.get("source"),
            "anomalie_station": seg.props.get("anomalie_station"),
            "anomalie_km": seg.props.get("anomalie_km"),
            "indice_amont": seg.props.get("indice_amont"),
            "indice_amont_detail": seg.props.get("indice_amont_detail"),
            "indice_amont_km": seg.props.get("indice_amont_km"),
            "longueur_m": round(seg.length, 1),
            "score": metrics.get("score", 0.0),
            "confiance": metrics.get("confiance"),
            "intrados": metrics.get("intrados"),
            "sinuosite": metrics.get("sinuosite"),
            "rayon_courbure_m": metrics.get("rayon_courbure_m"),
            "largeur_estimee_m": metrics.get("largeur_estimee_m"),
            "pente_locale": metrics.get("pente_locale"),
            "pente_amont": metrics.get("pente_amont"),
            "chevelu_amont_km": metrics.get("chevelu_amont_km"),
            "largeur_vallee_m": metrics.get("largeur_vallee_m"),
            "largeur_mesuree": bool(metrics.get("largeur_mesuree")),
            "nature_du_lit": metrics.get("nature_du_lit"),
            "lit_stagnant": bool(metrics.get("lit_stagnant")),
            "acces_m": metrics.get("acces_m"),
            "acces_voie": metrics.get("acces_voie"),
            "confluence_m": metrics.get("confluence_m"),
            "piegeage": metrics.get("piegeage"),
            "disponibilite": metrics.get("disponibilite"),
            "altitude_m": metrics.get("altitude_m"),
            "explication": metrics.get("explication", []),
        }
        # Sous-scores a plat : la carte rejoue la ponderation sans re-interroger
        # le serveur, ce qui rend les curseurs instantanes.
        #
        # `null` et 0.0 ne disent PAS la meme chose, et les confondre faussait
        # tout rejeu. Un critere non calculable est ignore par la moyenne, qui
        # se renormalise sur les autres ; ecrit 0.0, il y entre et la tire vers
        # le bas. Sur le jeu de demonstration, ou l'anomalie geochimique n'est
        # pas calculable faute de station, 0,4053 devenait 0,2511 -- trente-huit
        # pour cent trop bas, pour un seuil de cible a 0,30.
        for key in CRITERIA:
            valeur = scores.get(key)
            props[f"s_{key}"] = None if valeur is None else round(float(valeur), 4)

        geom = reproject(seg.geometry, projected_crs, geographic_crs)
        features.append(feature(geom, props))
    return features


def write(path: str | Path, segments, projected_crs: str, weights: dict[str, float],
          bbox=None, threshold: float = 0.55) -> Path:
    features = segments_to_features(segments, projected_crs)
    metadata = {
        "genere_par": "orpailleur",
        # Un releve de terrain doit pouvoir dire QUEL code l'a predit : le
        # modele evoluera, et un « rien » note aujourd'hui ne contredit que la
        # version qui tournait ce jour-la. Meme raison que le tampon porte par
        # les rapports de controle.
        "code": version_du_code(),
        "criteres": [{"cle": k, "libelle": LABELS[k], "poids": round(weights.get(k, 0.0), 4)} for k in CRITERIA],
        "seuil_cible": threshold,
        "emprise": list(bbox) if bbox else None,
        "nb_troncons": len(features),
        "nb_cibles": sum(1 for f in features if f["properties"]["score"] >= threshold),
    }
    out = write_geojson(path, features, metadata=metadata)
    log.info("Export : %s (%d troncons, %d cibles)", out, metadata["nb_troncons"], metadata["nb_cibles"])
    return out


def write_occurrences(path: str | Path, occurrences, projected_crs: str,
                      geographic_crs: str = "EPSG:4326") -> Path | None:
    """Exporte gites et anciennes mines comme couche cartographique.

    Les afficher change la lecture d'une cible : on ne voit plus seulement un
    troncon bien note, on voit d'ou vient la note.
    """
    if not len(occurrences):
        return None

    from . import substances

    features = []
    for geom, klass, etiquette, champs in zip(
            occurrences.geometries, occurrences.classes,
            occurrences.etiquettes, occurrences.champs):
        # Les emprises sont parfois minuscules a l'echelle de la carte : on
        # positionne un point representatif, toujours a l'interieur de l'objet.
        point = geom if geom.geom_type == "Point" else geom.representative_point()
        brut = champs.get("c_substance") or champs.get("substance")
        lu = substances.lire(brut)
        features.append(feature(reproject(point, projected_crs, geographic_crs), {
            "classe": klass,
            "aurifere": klass.endswith("_or"),
            "genre": "mine" if klass.startswith("mine") else "gite",
            "detail": etiquette,
            "nom": champs.get("nom_gite") or champs.get("nom_site") or _nom_depuis(etiquette),
            "substance_brute": brut,
            "substance_principale": lu["principale"] if lu else None,
            "substances_accessoires": lu["accessoires"] if lu else [],
            "or_principal": bool(lu and lu["or_principal"]),
            # Tout le reste, tel que publie : plusieurs champs sont des codes
            # dont les tables ne sont pas diffusees, mais les afficher permet au
            # moins le recoupement avec SIG Mines France.
            "champs": {k: v for k, v in champs.items()
                       if v not in (None, "", "0") and not k.startswith("x_l2")
                       and not k.startswith("y_l2")},
        }))

    out = write_geojson(path, features, metadata={
        "genere_par": "orpailleur",
        "nb_occurrences": len(features),
        "nb_auriferes": sum(1 for f in features if f["properties"]["aurifere"]),
    })
    log.info("Export des occurrences : %s (%d objets)", out, len(features))
    return out


def _nom_depuis(etiquette: str) -> str:
    """Extrait un nom lisible de l'etiquette "champ=valeur | champ=valeur"."""
    for morceau in etiquette.split(" | "):
        if "=" in morceau:
            cle, valeur = morceau.split("=", 1)
            if "nom" in cle.lower():
                return valeur.strip()
    return etiquette.split(" | ")[0][:60] if etiquette else "occurrence"


def write_report(path: str | Path, segments, top: int = 25) -> Path:
    """Fiche texte des meilleures cibles, imprimable avant une sortie terrain."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(segments, key=lambda s: -s.metrics.get("score", 0.0))[:top]

    lines = ["CIBLES PRIORITAIRES", "=" * 72, ""]
    for rank, seg in enumerate(ordered, 1):
        m = seg.metrics
        centre = seg.geometry.interpolate(seg.length / 2)
        nom = seg.props.get("nom") or SANS_NOM
        lines.append(f"{rank:>3}. {nom}  --  score {m.get('score', 0):.3f}"
                     f"  (confiance {m.get('confiance')})")
        lines.append(f"     Lambert-93 : {centre.x:.0f} E, {centre.y:.0f} N"
                     f"   |  altitude {m.get('altitude_m')} m  |  longueur {seg.length:.0f} m")
        if seg.props.get("indice_amont"):
            detail = seg.props.get("indice_amont_detail") or ""
            km = seg.props.get("indice_amont_km")
            distance = f" a {km} km" if km is not None else ""
            lines.append(f"     Indice amont : {seg.props['indice_amont']}{distance}")
            if detail:
                lines.append(f"       {detail}")
        lines.append(f"     Rive a prospecter : {m.get('intrados')}"
                     f"   |  sinuosite {m.get('sinuosite')}  |  pente locale {m.get('pente_locale')}")
        for contribution in m.get("explication", []):
            lines.append(f"       - {contribution['libelle']} : {contribution['score']:.2f}")
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    log.info("Rapport : %s (%d cibles)", path, len(ordered))
    return path
