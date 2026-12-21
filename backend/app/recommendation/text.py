"""Texte décrivant un lieu, source de son embedding.

Seuls 11 lieux sur 170 ont une description : le texte est composé du nom (et de ses variantes),
de la catégorie (français et anglais), des tags OSM descriptifs et de la description quand elle
existe. La composition est déterministe : même lieu, même texte, même vecteur.
"""

import re
import unicodedata
from typing import Any

# Tags OSM qui décrivent la nature d'un lieu (valeurs utiles à la similarité sémantique).
DESCRIPTIVE_TAGS = (
    "tourism",
    "historic",
    "museum",
    "amenity",
    "leisure",
    "shop",
    "craft",
    "cuisine",
    "religion",
    "building",
    "heritage",
    "artwork_type",
    "garden:type",
    "diet:vegetarian",
    "outdoor_seating",
    "rooftop",
)

# Traductions françaises des valeurs les plus fréquentes : rapprochent les centres d'intérêt
# saisis en français des tags OSM (anglais).
TAG_VALUE_FR = {
    "museum": "musée",
    "attraction": "attraction touristique",
    "viewpoint": "point de vue panoramique",
    "gallery": "galerie d'art",
    "artwork": "œuvre d'art",
    "palace": "palais",
    "monument": "monument historique",
    "castle": "forteresse",
    "city_gate": "porte de la médina",
    "ruins": "ruines",
    "tomb": "tombeau",
    "mosque": "mosquée",
    "madrasa": "médersa école coranique",
    "restaurant": "restaurant",
    "cafe": "café",
    "marketplace": "marché souk",
    "park": "parc",
    "garden": "jardin",
    "spa": "spa bien-être",
    "public_bath": "hammam bain traditionnel",
    "moroccan": "cuisine marocaine traditionnelle tajine couscous",
    "regional": "cuisine régionale",
    "vegetarian": "végétarien",
    "italian": "cuisine italienne",
    "french": "cuisine française",
    "international": "cuisine internationale",
    "coffee_shop": "café",
    "art": "art",
    "crafts": "artisanat",
    "handicraft": "artisanat",
    "carpet": "tapis",
    "leather": "cuir maroquinerie",
    "jewelry": "bijoux",
    "islamic": "islam",
    "muslim": "musulman",
}


def poi_text(
    *,
    name: str,
    category_fr: str,
    category_en: str,
    tags: dict[str, Any] | None,
    description: str | None,
    name_variants: dict[str, str] | None = None,
) -> str:
    tags = tags or {}
    names = [name]
    for variant in (name_variants or {}).values():
        if isinstance(variant, str) and variant not in names:
            names.append(variant)
    descriptors: list[str] = []
    for key in DESCRIPTIVE_TAGS:
        raw = tags.get(key)
        if not isinstance(raw, str) or raw in ("no", ""):
            continue
        for value in raw.split(";"):
            value = value.strip()
            if not value:
                continue
            if value == "yes":
                value = key.replace("_", " ").replace(":", " ")
            label = TAG_VALUE_FR.get(value, value.replace("_", " "))
            if label not in descriptors:
                descriptors.append(label)
    parts = [" / ".join(names), f"{category_fr} ({category_en})"]
    if descriptors:
        parts.append(", ".join(descriptors))
    if description:
        parts.append(description.strip())
    return ". ".join(parts)


def normalize_words(text: str) -> set[str]:
    """Mots sans accents ni casse, de 3 lettres ou plus (repli par mots-clés)."""
    stripped = unicodedata.normalize("NFKD", text.lower())
    stripped = "".join(c for c in stripped if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", stripped)
    # Pluriel simple (« jardins » = « jardin ») : suffisant pour un repli.
    return {w[:-1] if len(w) > 4 and w.endswith(("s", "x")) else w for w in words if len(w) >= 3}
