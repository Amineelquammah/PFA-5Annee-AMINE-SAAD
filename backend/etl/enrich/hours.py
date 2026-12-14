"""E5.3 : horaires observés (E4) et horaires supposés des catégories (docs/adr/006, D6).

- opening_hours : l'enregistrement E4 est conservé INTACT et enveloppé de sa provenance
  (origin, source, observed_at). Rien n'y est ajouté, retiré ou réinterprété.
- assumed_opening_hours : hypothèse issue de categories.yaml (fallback_opening_hours), dans un
  champ séparé, origin « assumed ». Elle ne porte NI hours_status NI parse_status : une
  hypothèse ne peut pas être confondue avec un horaire OSM.

Règles, selon le hours_status E4 :
- osm_parsed   -> aucune hypothèse (les horaires OSM interprétés suffisent) ;
- osm_unparsed -> aucune hypothèse, avertissement unparsed_hours_no_assumption : la valeur OSM
                  existe et peut contenir une information (jour de fermeture) qu'un repli
                  « Mo-Su » contredirait (décision D-2) ;
- unknown      -> hypothèse de la catégorie ; catégorie absente de la configuration :
                  hypothèse manquante et avertissement unknown_category.

Les replis sont interprétés une seule fois par catégorie, par le même module que E4
(app/domain/opening_hours), à la date de référence déduite des données (jamais de l'horloge).
Un repli qui n'est pas une grille hebdomadaire stable et sans ambiguïté bloque le traitement.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from app.domain.opening_hours import ParseStatus
from app.domain.opening_hours.analyzer import analyze
from etl.enrich.schema import EnrichInputs, JoinedPlace
from etl.enrich.values import (
    CATEGORIES_SOURCE,
    EnrichValueError,
    ValueWarning,
    _osm_reference,
)
from etl.hours.service import HoursError, reference_date
from etl.settings import CategoriesConfig

WeeklyHours = Mapping[str, list[dict[str, str]]]  # format E4 : {"mo": [{"start", "end", "state"}]}


class EnrichHoursError(Exception):
    """Horaires de repli inexploitables, date de référence introuvable ou provenance absente."""


@dataclass(frozen=True)
class AssumedHours:
    """Horaires SUPPOSÉS d'une catégorie (origin « assumed »), jamais présentés comme confirmés.

    Invariant : présents <=> origin « assumed », valeur brute, grille et source renseignées.
    Aucun champ hours_status ni parse_status, par construction.
    """

    status: Literal["present", "missing"]
    origin: Literal["assumed"] | None
    raw: str | None
    weekly: WeeklyHours | None
    is_24_7: bool
    basis: str
    source: str | None

    def __post_init__(self) -> None:
        if self.status == "present":
            if (
                self.origin != "assumed"
                or self.raw is None
                or self.weekly is None
                or self.source is None
            ):
                raise ValueError("des horaires supposés exigent origine, valeur, grille et source")
        elif self.status == "missing":
            if any(v is not None for v in (self.origin, self.raw, self.weekly, self.source)) or (
                self.is_24_7
            ):
                raise ValueError("des horaires supposés manquants n'ont ni origine ni valeur")
        else:
            raise ValueError(f"statut inconnu : {self.status!r}")

    def to_dict(self) -> dict[str, Any]:
        value = None
        if self.status == "present":
            value = {"raw": self.raw, "weekly": copy.deepcopy(dict(self.weekly or {}))}
            value["is_24_7"] = self.is_24_7
        return {
            "value": value,
            "status": self.status,
            "origin": self.origin,
            "basis": self.basis,
            "source": self.source,
            "observed_at": None,
        }


@dataclass(frozen=True)
class ObservedHours:
    """Enregistrement E4 « opening_hours » intact, avec sa provenance OSM.

    origin « osm » si le tag opening_hours existe dans OSM (même non interprétable), None sinon.
    """

    record: Mapping[str, Any]
    origin: Literal["osm"] | None
    basis: str
    source: str | None
    observed_at: str | None

    def __post_init__(self) -> None:
        if self.origin == "osm" and (self.source is None or self.observed_at is None):
            raise ValueError("des horaires OSM exigent leur source et la date des données")
        if self.origin is None and (self.source is not None or self.observed_at is not None):
            raise ValueError("des horaires absents d'OSM n'ont ni source ni date")

    def to_dict(self) -> dict[str, Any]:
        return {
            "record": copy.deepcopy(dict(self.record)),
            "origin": self.origin,
            "basis": self.basis,
            "source": self.source,
            "observed_at": self.observed_at,
        }


@dataclass(frozen=True)
class PlaceHours:
    place_id: str
    opening_hours: ObservedHours
    assumed_opening_hours: AssumedHours
    warnings: tuple[ValueWarning, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "opening_hours": self.opening_hours.to_dict(),
            "assumed_opening_hours": self.assumed_opening_hours.to_dict(),
            "warnings": [warning.to_dict() for warning in self.warnings],
        }


# ---------------------------------------------------------------------------
# Horaires de repli des catégories
# ---------------------------------------------------------------------------


def fallback_hours(categories: CategoriesConfig, reference: date) -> dict[str, AssumedHours]:
    """Interprète le repli de chaque catégorie ; EnrichHoursError s'il n'est pas exploitable.

    Exigé : syntaxe interprétée sans correction, grille hebdomadaire stable (identique sur les
    semaines de référence) et au moins une plage d'ouverture. Tous les problèmes sont signalés.
    """
    problems: list[str] = []
    fallbacks: dict[str, AssumedHours] = {}
    for category in categories.by_priority():
        raw = category.fallback_opening_hours.value
        analysis = analyze(raw, reference=reference)
        label = f"categories.yaml : repli de « {category.code} » ({raw!r})"
        if analysis.parse_status is not ParseStatus.PARSED:
            detail = "; ".join(analysis.reasons) or analysis.parse_status.value
            problems.append(f"{label} non interprétable sans correction : {detail}")
            continue
        if analysis.weekly is None or analysis.weekly_variable:
            problems.append(f"{label} : pas de grille hebdomadaire stable")
            continue
        if analysis.always_closed or analysis.open_end:
            problems.append(f"{label} : toujours fermé ou sans heure de fermeture")
            continue
        fallbacks[category.code] = AssumedHours(
            status="present",
            origin="assumed",
            raw=raw,
            weekly=analysis.to_dict()["weekly"],  # format E4, produit par le même module
            is_24_7=analysis.is_24_7,
            basis=(
                f"horaires inconnus dans OSM ; hypothèse de la catégorie {category.code} "
                "(jamais un horaire confirmé)"
            ),
            source=CATEGORIES_SOURCE,
        )
    if problems:
        raise EnrichHoursError("horaires de repli invalides :\n- " + "\n- ".join(problems))
    return fallbacks


# ---------------------------------------------------------------------------
# Horaires d'un lieu
# ---------------------------------------------------------------------------


def _missing(basis: str) -> AssumedHours:
    return AssumedHours("missing", None, None, None, False, basis, None)


def observed_hours(place: JoinedPlace) -> ObservedHours:
    """Enregistrement E4 intact et provenance tirée de source_attribute (attribut E3 recopié).

    Le statut E4 et la présence du tag doivent concorder : « unknown » <=> aucun tag.
    """
    record = place.hours["opening_hours"]
    attribute = place.hours.get("source_attribute")
    has_tag = isinstance(attribute, Mapping) and attribute.get("status") != "missing"
    if has_tag != (record["hours_status"] != "unknown"):
        raise EnrichHoursError(
            f"{place.place_id} : hours_status {record['hours_status']!r} incohérent avec "
            f"l'attribut opening_hours ({'présent' if has_tag else 'absent'})"
        )
    if not has_tag:
        return ObservedHours(record, None, "aucun tag opening_hours dans OSM", None, None)
    assert isinstance(attribute, Mapping)
    try:
        source, observed_at = _osm_reference(place, attribute)
    except EnrichValueError as exc:
        raise EnrichHoursError(str(exc)) from None
    return ObservedHours(
        record,
        "osm",
        f"tag opening_hours OSM ({record['hours_status']}, interprété par E4)",
        source,
        observed_at,
    )


def place_hours(place: JoinedPlace, fallbacks: Mapping[str, AssumedHours]) -> PlaceHours:
    """Horaires observés et supposés d'un lieu (règles en tête de module)."""
    observed = observed_hours(place)
    status = observed.record["hours_status"]
    warnings: list[ValueWarning] = []
    if status == "osm_parsed":
        assumed = _missing("horaires OSM interprétés : aucune hypothèse")
    elif status == "osm_unparsed":
        assumed = _missing("horaires OSM non interprétables : aucune hypothèse appliquée")
        warnings.append(
            ValueWarning(
                "unparsed_hours_no_assumption",
                f"opening_hours={observed.record.get('raw')!r} non interprétable : aucun repli, "
                "pour ne pas contredire la valeur OSM",
            )
        )
    elif status == "unknown":
        fallback = fallbacks.get(place.category)
        if fallback is None:
            assumed = _missing(f"horaires inconnus ; aucun repli pour « {place.category} »")
            warnings.append(
                ValueWarning(
                    "unknown_category",
                    f"catégorie « {place.category} » absente de categories.yaml : aucun repli",
                )
            )
        else:
            assumed = fallback
    else:
        raise EnrichHoursError(f"{place.place_id} : hours_status {status!r} inconnu")
    return PlaceHours(place.place_id, observed, assumed, tuple(warnings))


def compute_hours(inputs: EnrichInputs, categories: CategoriesConfig) -> tuple[PlaceHours, ...]:
    """Horaires de chaque lieu, dans l'ordre des place_id ; aucun lieu n'est omis."""
    try:
        reference = reference_date([place.place for place in inputs.places])
    except HoursError as exc:
        raise EnrichHoursError(str(exc)) from None
    fallbacks = fallback_hours(categories, reference)
    return tuple(place_hours(place, fallbacks) for place in inputs.places)
