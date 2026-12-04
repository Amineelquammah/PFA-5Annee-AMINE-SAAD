from enum import StrEnum


class PoiSource(StrEnum):
    OSM = "osm"
    MANUAL = "manual"


class OsmType(StrEnum):
    NODE = "node"
    WAY = "way"
    RELATION = "relation"


class HoursStatus(StrEnum):
    """Fiabilité des horaires d'ouverture d'un lieu.

    verified / osm_parsed  -> contrainte stricte dans l'optimiseur
    osm_unparsed / unknown -> horaires par défaut de la catégorie,
                              contrainte souple + avertissement
    """

    VERIFIED = "verified"
    OSM_PARSED = "osm_parsed"
    OSM_UNPARSED = "osm_unparsed"
    UNKNOWN = "unknown"


class CurationStatus(StrEnum):
    AUTO = "auto"
    REVIEWED = "reviewed"


class TransportMode(StrEnum):
    FOOT = "foot"
    CAR = "car"
