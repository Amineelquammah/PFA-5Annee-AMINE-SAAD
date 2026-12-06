"""Génération des requêtes Overpass QL à partir des règles de categories.yaml.

Exemple pour la catégorie « museum » :

    [out:json][timeout:90][bbox:31.54,-8.09,31.72,-7.88];
    (
      nwr["tourism"~"^(museum|gallery)$"];
      nwr["amenity"="arts_centre"];
    );
    out center tags;

- nwr : nœuds, voies et relations (un palais ou un jardin est souvent un polygone) ;
- out center tags : point central + tags, sans la géométrie complète (réponse légère) ;
- motif ancré ^(...)$ : évite les correspondances partielles ("park" ne capture pas "parking").
"""

from __future__ import annotations

import hashlib
import re

from etl.settings import BBox, Category, OsmCondition


def _quote(value: str) -> str:
    """Échappe une valeur placée entre guillemets doubles dans une requête Overpass."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def condition_filter(condition: OsmCondition) -> str:
    key = _quote(condition.key)
    if condition.values is None:  # "*" : tag présent, valeur quelconque
        return f'["{key}"]'
    if len(condition.values) == 1:
        return f'["{key}"="{_quote(condition.values[0])}"]'
    alternatives = "|".join(re.escape(value) for value in condition.values)
    return f'["{key}"~"{_quote(f"^({alternatives})$")}"]'


def build_category_query(category: Category, bbox: BBox, timeout_s: int) -> str:
    statements = "\n".join(
        "  nwr" + "".join(condition_filter(c) for c in rule.conditions) + ";"
        for rule in category.osm_rules
    )
    return (
        f"[out:json][timeout:{timeout_s}]"
        f"[bbox:{bbox.south},{bbox.west},{bbox.north},{bbox.east}];\n"
        f"(\n{statements}\n);\n"
        "out center tags;\n"
    )


def query_sha256(query: str) -> str:
    """Empreinte de la requête : permet de détecter, à la reprise, une règle modifiée."""
    return hashlib.sha256(query.encode("utf-8")).hexdigest()
