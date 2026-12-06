"""Lecture des éléments OSM contenus dans les réponses brutes.

- nœud : latitude / longitude ;
- voie ou relation : point central fourni par "out center" ;
- élément sans coordonnées : écarté et compté ;
- élément présent dans plusieurs lots (ex. musée historique) : fusionné UNIQUEMENT sur son
  identifiant OSM (type + id), qui désigne exactement le même objet. Aucune fusion par nom ou
  par proximité ici : c'est le rôle du dédoublonnage de l'étape E3.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from etl.extract.raw_store import BatchStatus, RawRun

OSM_TYPES = frozenset({"node", "way", "relation"})


@dataclass(frozen=True)
class OsmElement:
    osm_type: str
    osm_id: int
    lat: float
    lon: float
    tags: Mapping[str, str]
    matched_batches: tuple[str, ...] = field(default=())  # lots dont les règles l'ont capturé

    @property
    def key(self) -> tuple[str, int]:
        return (self.osm_type, self.osm_id)


@dataclass(frozen=True)
class ElementsSummary:
    elements: tuple[OsmElement, ...]
    total_raw: int  # éléments lus, doublons d'identifiant compris
    without_coordinates: int
    in_several_batches: int


def parse_element(raw: Mapping[str, Any]) -> OsmElement | None:
    """Convertit un élément brut ; renvoie None s'il est inexploitable (type ou coordonnées)."""
    osm_type = raw.get("type")
    if osm_type not in OSM_TYPES or "id" not in raw:
        return None
    position = raw if osm_type == "node" else (raw.get("center") or {})
    lat, lon = position.get("lat"), position.get("lon")
    if lat is None or lon is None:
        return None
    tags = {str(k): str(v) for k, v in (raw.get("tags") or {}).items()}
    return OsmElement(osm_type, int(raw["id"]), float(lat), float(lon), MappingProxyType(tags))


def collect_elements(batches: Iterable[tuple[str, Mapping[str, Any]]]) -> ElementsSummary:
    """Réunit les éléments de plusieurs lots, sans doublon d'identifiant OSM."""
    merged: dict[tuple[str, int], OsmElement] = {}
    sources: dict[tuple[str, int], list[str]] = {}
    total_raw = 0
    without_coordinates = 0

    for category, data in batches:
        for raw in data.get("elements", []):
            total_raw += 1
            element = parse_element(raw)
            if element is None:
                without_coordinates += 1
                continue
            if element.key not in merged:
                merged[element.key] = element
                sources[element.key] = []
            if category not in sources[element.key]:
                sources[element.key].append(category)

    elements = tuple(
        replace(element, matched_batches=tuple(sources[key])) for key, element in merged.items()
    )
    return ElementsSummary(
        elements=elements,
        total_raw=total_raw,
        without_coordinates=without_coordinates,
        in_several_batches=sum(1 for cats in sources.values() if len(cats) > 1),
    )


def load_run_elements(run: RawRun) -> ElementsSummary:
    """Éléments de tous les lots terminés d'une collecte (empreintes vérifiées)."""
    done = [r.category for r in run.batches() if r.status is BatchStatus.DONE]
    return collect_elements((category, run.read_batch(category)) for category in done)
