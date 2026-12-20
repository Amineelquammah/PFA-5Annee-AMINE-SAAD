"""E5.4 : fiabilité, complétude, qualité, éligibilité, osm_notoriety_proxy et rank_score
(docs/adr/006, D1 et D2).

- fiabilité  = moyenne de name (0 si E3 a marqué generic_name, sinon 1, quelle que soit l'écriture)
               et position (1 pour un nœud OSM, 0,5 pour un centre calculé) ;
               l'avertissement no_latin_name n'entre pas dans le score ;
- complétude = somme pondérée de valeurs PRÉSENTES DANS OSM (attribut E3 au statut « present »,
               horaires E4) ; une valeur estimée, supposée, invalide ou manquante vaut 0 ;
- qualité    = 0,5 × fiabilité + 0,5 × complétude ; éligible si qualité ≥ min_quality ;
- osm_notoriety_proxy : indice indirect de notoriété issu d'OpenStreetMap (pas une popularité
               réelle), somme de signaux OSM observés plafonnée à 1 ;
- rank_score = poids_qualité × qualité + poids_notoriété × osm_notoriety_proxy (curation.yaml).

Calcul exact en Decimal ; chaque score publié est arrondi à 6 décimales (ROUND_HALF_UP), et les
scores composés sont calculés à partir des valeurs publiées : les formules se vérifient exactement
sur le fichier de sortie. L'éligibilité compare la qualité arrondie au seuil.
La pertinence touristique est calculée à part (relevance.py). Les enregistrements E3/E4 ne sont
jamais modifiés ; aucun fichier n'est écrit ici (E5.7).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from types import MappingProxyType
from typing import Any

from etl.enrich.relevance import attribute_present, heritage_keys, place_tags, relevance_rules
from etl.enrich.schema import EnrichInputs, JoinedPlace
from etl.settings import SCORE_DECIMAL_PLACES, CurationConfig

SCORING_VERSION = 1
SCORE_QUANTUM = Decimal(1).scaleb(-SCORE_DECIMAL_PLACES)  # 0.000001
SCORE_ROUNDING = ROUND_HALF_UP
ZERO = Decimal(0)
ONE = Decimal(1)

QUALITY_WEIGHTS: Mapping[str, Decimal] = MappingProxyType(
    {"reliability": Decimal("0.5"), "completeness": Decimal("0.5")}
)

# Fiabilité
RELIABILITY_WEIGHTS: Mapping[str, Decimal] = MappingProxyType(
    {"name": Decimal("0.5"), "position": Decimal("0.5")}
)
GENERIC_NAME_WARNING = "generic_name"
EXACT_POSITION_SOURCES: frozenset[str] = frozenset({"node"})
APPROX_POSITION_SOURCES: frozenset[str] = frozenset({"way_center", "relation_center"})
APPROX_POSITION_SCORE = Decimal("0.5")

# Complétude
COMPLETENESS_WEIGHTS: Mapping[str, Decimal] = MappingProxyType(
    {
        "hours": Decimal("0.30"),
        "description": Decimal("0.20"),
        "reference": Decimal("0.15"),
        "contact": Decimal("0.15"),
        "address": Decimal("0.10"),
        "practical": Decimal("0.10"),
    }
)
HOURS_STATUS_SCORES: Mapping[str, Decimal] = MappingProxyType(
    {"osm_parsed": ONE, "osm_unparsed": Decimal("0.25"), "unknown": ZERO}
)
# Composante -> attributs E3 dont un seul suffit (statut « present »).
COMPLETENESS_ATTRIBUTES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "description": ("description",),
        "reference": ("wikidata", "wikipedia"),
        "contact": ("website", "phone"),
        "address": ("street",),
        "practical": ("fee", "charge", "cuisine"),
    }
)

# osm_notoriety_proxy
NOTORIETY_POINTS: Mapping[str, Decimal] = MappingProxyType(
    {
        "wikidata": Decimal("0.35"),
        "wikipedia": Decimal("0.25"),
        "tourism_attraction": Decimal("0.15"),
        "heritage": Decimal("0.15"),
    }
)
NAME_LANGUAGE_POINTS = Decimal("0.025")
MAX_NAME_LANGUAGES = 4
# Langue du nom : name:fr, name:ary… ; name:1 ou name:ar:1 ne sont pas des langues.
NAME_LANGUAGE_KEY = re.compile(r"name:[a-z]{2,3}")
NOTORIETY_DESCRIPTION = (
    "indice indirect de notoriété issu d'OpenStreetMap (signaux OSM observés), "
    "pas une popularité réelle"
)

QUALITY_BELOW_MIN = "quality_below_min"


class EnrichScoreError(Exception):
    """Enregistrement E3/E4 inattendu (coordonnées ou horaires mal formés)."""


def quantize(value: Decimal) -> Decimal:
    """Arrondi d'un score publié : 6 décimales, ROUND_HALF_UP."""
    return value.quantize(SCORE_QUANTUM, rounding=SCORE_ROUNDING)


def score_number(value: Decimal) -> int | float:
    """Valeur JSON d'un score arrondi (entier si la valeur est entière)."""
    return int(value) if value == value.to_integral_value() else float(value)


@dataclass(frozen=True)
class ScoreComponent:
    """Composante d'un score, dans [0, 1], et la donnée observée qui la justifie."""

    score: Decimal
    basis: str

    def to_dict(self) -> dict[str, Any]:
        return {"score": score_number(self.score), "basis": self.basis}


@dataclass(frozen=True)
class WeightedScore:
    """Score agrégé (fiabilité ou complétude) et ses composantes, dans l'ordre de l'ADR."""

    score: Decimal
    components: tuple[tuple[str, ScoreComponent], ...]

    def component(self, name: str) -> ScoreComponent:
        return dict(self.components)[name]

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": score_number(self.score),
            "components": {name: component.to_dict() for name, component in self.components},
        }


@dataclass(frozen=True)
class NotorietySignal:
    code: str
    points: Decimal
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "points": score_number(self.points), "detail": self.detail}


@dataclass(frozen=True)
class NotorietyProxy:
    """osm_notoriety_proxy : somme des points des signaux, plafonnée à 1."""

    score: Decimal
    signals: tuple[NotorietySignal, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": score_number(self.score),
            "signals": [signal.to_dict() for signal in self.signals],
        }


@dataclass(frozen=True)
class EligibilityReason:
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class Eligibility:
    """Éligibilité fondée sur la seule qualité des données (pas sur la pertinence touristique)."""

    eligible: bool
    reasons: tuple[EligibilityReason, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"eligible": self.eligible, "reasons": [r.to_dict() for r in self.reasons]}


@dataclass(frozen=True)
class PlaceScores:
    place_id: str
    reliability: WeightedScore
    completeness: WeightedScore
    quality: Decimal
    osm_notoriety_proxy: NotorietyProxy
    rank_score: Decimal
    eligibility: Eligibility

    def scores_dict(self) -> dict[str, Any]:
        """Bloc « scores » d'un lieu de places_enriched.json."""
        return {
            "reliability": self.reliability.to_dict(),
            "completeness": self.completeness.to_dict(),
            "quality": score_number(self.quality),
            "osm_notoriety_proxy": self.osm_notoriety_proxy.to_dict(),
            "rank_score": score_number(self.rank_score),
        }

    def to_dict(self) -> dict[str, Any]:
        return {"scores": self.scores_dict(), "eligibility": self.eligibility.to_dict()}


# ---------------------------------------------------------------------------
# Fiabilité
# ---------------------------------------------------------------------------


def _warnings(place: JoinedPlace) -> tuple[str, ...]:
    warnings = place.place.get("warnings", ())
    if not isinstance(warnings, list | tuple):
        raise EnrichScoreError(f"{place.place_id} : avertissements E3 mal formés")
    return tuple(warnings)


def name_component(place: JoinedPlace) -> ScoreComponent:
    name = place.place.get("name")
    display = name.get("display") if isinstance(name, Mapping) else None
    if not isinstance(display, str) or not display.strip():
        return ScoreComponent(ZERO, "nom vide")
    if GENERIC_NAME_WARNING in _warnings(place):
        return ScoreComponent(ZERO, "nom générique (avertissement E3 generic_name)")
    return ScoreComponent(ONE, "nom exploitable (toute écriture acceptée)")


def position_component(place: JoinedPlace) -> ScoreComponent:
    coordinates = place.place.get("coordinates")
    source = coordinates.get("coord_source") if isinstance(coordinates, Mapping) else None
    if source in EXACT_POSITION_SOURCES:
        return ScoreComponent(ONE, f"position exacte ({source})")
    if source in APPROX_POSITION_SOURCES:
        return ScoreComponent(APPROX_POSITION_SCORE, f"centre calculé ({source})")
    raise EnrichScoreError(f"{place.place_id} : coord_source inconnu ({source!r})")


def reliability(place: JoinedPlace) -> WeightedScore:
    components = (("name", name_component(place)), ("position", position_component(place)))
    return _weighted(components, RELIABILITY_WEIGHTS)


# ---------------------------------------------------------------------------
# Complétude
# ---------------------------------------------------------------------------


def hours_component(place: JoinedPlace) -> ScoreComponent:
    opening_hours = place.hours.get("opening_hours")
    status = opening_hours.get("hours_status") if isinstance(opening_hours, Mapping) else None
    if status not in HOURS_STATUS_SCORES:
        raise EnrichScoreError(f"{place.place_id} : hours_status E4 inconnu ({status!r})")
    return ScoreComponent(HOURS_STATUS_SCORES[status], f"horaires E4 : {status}")


def attributes_component(place: JoinedPlace, names: tuple[str, ...]) -> ScoreComponent:
    present = [name for name in names if attribute_present(place, name)]
    if present:
        return ScoreComponent(ONE, "présent dans OSM : " + ", ".join(present))
    return ScoreComponent(ZERO, "absent d'OSM ou invalide : " + ", ".join(names))


def completeness(place: JoinedPlace) -> WeightedScore:
    components = [("hours", hours_component(place))]
    components += [
        (name, attributes_component(place, attributes))
        for name, attributes in COMPLETENESS_ATTRIBUTES.items()
    ]
    return _weighted(tuple(components), COMPLETENESS_WEIGHTS)


def _weighted(
    components: tuple[tuple[str, ScoreComponent], ...], weights: Mapping[str, Decimal]
) -> WeightedScore:
    total = sum((weights[name] * component.score for name, component in components), ZERO)
    return WeightedScore(quantize(total), components)


# ---------------------------------------------------------------------------
# osm_notoriety_proxy
# ---------------------------------------------------------------------------


def name_languages(tags: Mapping[str, str]) -> tuple[str, ...]:
    """Langues du nom (clés name:xx ou name:xxx), triées."""
    return tuple(
        sorted(key.removeprefix("name:") for key in tags if NAME_LANGUAGE_KEY.fullmatch(key))
    )


def osm_notoriety_proxy(place: JoinedPlace) -> NotorietyProxy:
    tags = place_tags(place)
    signals: list[NotorietySignal] = []
    for name in ("wikidata", "wikipedia"):
        if attribute_present(place, name):
            signals.append(NotorietySignal(name, NOTORIETY_POINTS[name], f"tag {name}"))
    if tags.get("tourism") == "attraction":
        signals.append(
            NotorietySignal(
                "tourism_attraction", NOTORIETY_POINTS["tourism_attraction"], "tourism=attraction"
            )
        )
    if keys := heritage_keys(tags):
        signals.append(NotorietySignal("heritage", NOTORIETY_POINTS["heritage"], ", ".join(keys)))
    if languages := name_languages(tags):
        counted = languages[:MAX_NAME_LANGUAGES]
        detail = f"{len(languages)} langue(s) du nom, {len(counted)} comptée(s) : " + ", ".join(
            counted
        )
        signals.append(
            NotorietySignal("name_languages", NAME_LANGUAGE_POINTS * len(counted), detail)
        )
    total = sum((signal.points for signal in signals), ZERO)
    return NotorietyProxy(quantize(min(total, ONE)), tuple(signals))


# ---------------------------------------------------------------------------
# Qualité, éligibilité et classement
# ---------------------------------------------------------------------------


def quality_score(reliability_score: Decimal, completeness_score: Decimal) -> Decimal:
    return quantize(
        QUALITY_WEIGHTS["reliability"] * reliability_score
        + QUALITY_WEIGHTS["completeness"] * completeness_score
    )


def eligibility(quality: Decimal, curation: CurationConfig) -> Eligibility:
    threshold = quantize(curation.min_quality)
    if quality >= threshold:
        return Eligibility(True, ())
    reason = EligibilityReason(
        QUALITY_BELOW_MIN, f"qualité {quality} inférieure au seuil min_quality {threshold}"
    )
    return Eligibility(False, (reason,))


def rank_score(quality: Decimal, notoriety: Decimal, curation: CurationConfig) -> Decimal:
    weights = curation.ranking
    return quantize(weights.quality * quality + weights.osm_notoriety_proxy * notoriety)


def place_scores(place: JoinedPlace, curation: CurationConfig) -> PlaceScores:
    rel = reliability(place)
    comp = completeness(place)
    quality = quality_score(rel.score, comp.score)
    notoriety = osm_notoriety_proxy(place)
    return PlaceScores(
        place.place_id,
        rel,
        comp,
        quality,
        notoriety,
        rank_score(quality, notoriety.score, curation),
        eligibility(quality, curation),
    )


def compute_scores(inputs: EnrichInputs, curation: CurationConfig) -> tuple[PlaceScores, ...]:
    """Scores de chaque lieu, dans l'ordre des place_id ; aucun lieu n'est omis."""
    return tuple(place_scores(place, curation) for place in inputs.places)


def _numbers(weights: Mapping[str, Decimal]) -> dict[str, int | float]:
    return {name: score_number(weight) for name, weight in weights.items()}


def scoring_parameters(curation: CurationConfig) -> dict[str, Any]:
    """Bloc « scoring » de places_enriched.json : formules, poids et seuil appliqués."""
    return {
        "version": SCORING_VERSION,
        "decimal_places": SCORE_DECIMAL_PLACES,
        "rounding": "ROUND_HALF_UP",
        "reliability": {
            "weights": _numbers(RELIABILITY_WEIGHTS),
            "name": f"0 si avertissement E3 {GENERIC_NAME_WARNING}, sinon 1 (toute écriture)",
            "position": {
                **{source: 1 for source in sorted(EXACT_POSITION_SOURCES)},
                **{
                    source: score_number(APPROX_POSITION_SCORE)
                    for source in sorted(APPROX_POSITION_SOURCES)
                },
            },
        },
        "completeness": {
            "weights": _numbers(COMPLETENESS_WEIGHTS),
            "hours": _numbers(HOURS_STATUS_SCORES),
            "attributes": {name: list(tags) for name, tags in COMPLETENESS_ATTRIBUTES.items()},
            "counted_status": "present",
        },
        "quality_formula": "0.5 × reliability + 0.5 × completeness",
        "min_quality": score_number(quantize(curation.min_quality)),
        "osm_notoriety_proxy_signals": {
            "description": NOTORIETY_DESCRIPTION,
            "points": _numbers(NOTORIETY_POINTS),
            "name_language_points": score_number(NAME_LANGUAGE_POINTS),
            "max_name_languages": MAX_NAME_LANGUAGES,
            "cap": 1,
        },
        "ranking_weights": {
            "quality": score_number(curation.ranking.quality),
            "osm_notoriety_proxy": score_number(curation.ranking.osm_notoriety_proxy),
        },
        "tourism_relevance_rules": relevance_rules(),
    }
