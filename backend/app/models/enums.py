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


# Horaires réellement connus ; pour les autres statuts, ils sont absents ou supposés.
KNOWN_HOURS_STATUSES = (HoursStatus.VERIFIED, HoursStatus.OSM_PARSED)


class CurationStatus(StrEnum):
    AUTO = "auto"
    REVIEWED = "reviewed"


class TransportMode(StrEnum):
    FOOT = "foot"
    CAR = "car"


class CoordPrecision(StrEnum):
    """Précision de la position d'un lieu (coordinates.precision d'E5).

    exact         -> point OSM (node)
    approx_center -> centre calculé d'un way ou d'une relation
    """

    EXACT = "exact"
    APPROX_CENTER = "approx_center"


class ValueOrigin(StrEnum):
    """Origine d'une valeur pratique (coût, durée) : jamais une valeur sans provenance (ADR 006)."""

    OSM = "osm"
    ESTIMATED = "estimated"
    ASSUMED = "assumed"
    MANUAL = "manual"


class TourismRelevance(StrEnum):
    """Pertinence touristique calculée par E5.4."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    SERVICE = "service"
    NOT_RELEVANT = "not_relevant"


class SelectionPhase(StrEnum):
    """Phase de la sélection finale (E5.6) qui a retenu le lieu."""

    MINIMUM = "minimum"
    TARGET = "target"
    FILL = "fill"
