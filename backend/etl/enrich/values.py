"""E5.2 : coût d'entrée et durée de visite de chaque lieu, avec provenance (docs/adr/006, D6).

Chaque valeur est un objet {value, status, origin, basis, source, observed_at} :
- origin « osm »       : lue dans un tag OSM (source = élément OSM, observed_at = date OSM) ;
- origin « estimated » : défaut de la catégorie (etl/config/categories.yaml), utilisé seulement si
  OSM ne fournit rien d'exploitable ; jamais présenté comme un prix officiel ;
- status « missing »   : ni valeur OSM ni défaut ; value et origin valent null.

Coût, premier cas applicable :
1. tag charge exploitable (un montant, exactement une mention du dirham) -> montant, osm ;
   sauf fee=no avec un montant positif : conflit, défaut de la catégorie et avertissement ;
2. fee=no -> 0, osm (un charge inexploitable est signalé par un avertissement) ;
3. fee=yes sans montant exploitable -> défaut de la catégorie, estimated ; si ce défaut vaut
   0 MAD, il contredit fee=yes : il est conservé, avec l'avertissement fee_yes_zero_estimate ;
4. aucun tag de coût exploitable -> défaut de la catégorie, estimated ;
5. catégorie absente de la configuration -> missing, avec avertissement (non bloquant).
Aucune conversion de devise ni interprétation approximative : un montant dans une autre devise,
une fourchette, plusieurs tarifs ou un nombre sans devise sont inexploitables.

Durée : toujours le défaut de la catégorie (estimated) ; aucun tag OSM ne la fournit.
Les enregistrements E3/E4 ne sont jamais modifiés.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from etl.enrich.schema import EnrichInputs, JoinedPlace
from etl.settings import CategoriesConfig, Category

Origin = Literal["osm", "estimated", "assumed", "manual"]
Status = Literal["present", "missing"]

ORIGINS: frozenset[str] = frozenset({"osm", "estimated", "assumed", "manual"})
CATEGORIES_SOURCE = "etl/config/categories.yaml"
CENT = Decimal("0.01")

_DIRHAM = r"(?:mad|dhs?|dirhams?|درهم)"
CHARGE_PATTERN = re.compile(
    rf"\s*(?:(?P<before>{_DIRHAM})\s*)?(?P<amount>\d+(?:[.,]\d{{1,2}})?)\s*(?P<after>{_DIRHAM})?\s*",
    re.IGNORECASE,
)


class EnrichValueError(Exception):
    """Enregistrement E3 inattendu (provenance OSM absente ou mal formée)."""


@dataclass(frozen=True)
class ValueWarning:
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class ProvenancedValue:
    """Valeur enrichie et sa provenance. Invariant : présente <=> valeur et origine non nulles."""

    value: Decimal | int | None
    status: Status
    origin: Origin | None
    basis: str
    source: str | None
    observed_at: str | None

    def __post_init__(self) -> None:
        if self.status == "present":
            if self.value is None or self.origin not in ORIGINS:
                raise ValueError("une valeur présente exige une valeur et une origine connue")
        elif self.status == "missing":
            if self.value is not None or self.origin is not None:
                raise ValueError("une valeur manquante n'a ni valeur ni origine")
        else:
            raise ValueError(f"statut inconnu : {self.status!r}")
        if self.origin == "osm" and (self.source is None or self.observed_at is None):
            raise ValueError("une valeur OSM exige sa source et la date des données")

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": _json_number(self.value),
            "status": self.status,
            "origin": self.origin,
            "basis": self.basis,
            "source": self.source,
            "observed_at": self.observed_at,
        }


@dataclass(frozen=True)
class PlaceValues:
    """Coût et durée d'un lieu, avec les avertissements produits pendant leur calcul."""

    place_id: str
    cost_mad: ProvenancedValue
    visit_duration_min: ProvenancedValue
    warnings: tuple[ValueWarning, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cost_mad": self.cost_mad.to_dict(),
            "visit_duration_min": self.visit_duration_min.to_dict(),
            "warnings": [warning.to_dict() for warning in self.warnings],
        }


def _json_number(value: Decimal | int | None) -> int | float | None:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


# ---------------------------------------------------------------------------
# Lecture des attributs E3
# ---------------------------------------------------------------------------


def parse_charge(raw: str) -> Decimal | None:
    """Montant en MAD d'un tag charge, ou None s'il n'est pas exploitable sans interprétation.

    Accepté : un seul nombre (décimales avec point ou virgule, 2 au plus) et exactement une mention
    du dirham avant ou après (Dh, DH, Dhs, MAD, dirham(s), درهم). Ex. « Dh 100 », « 12,50 MAD ».
    """
    match = CHARGE_PATTERN.fullmatch(raw)
    if match is None or (match["before"] is None) == (match["after"] is None):
        return None
    return Decimal(match["amount"].replace(",", ".")).quantize(CENT)


def _attribute(place: JoinedPlace, name: str) -> Mapping[str, Any] | None:
    attribute = place.place["attributes"].get(name)
    if not isinstance(attribute, Mapping) or attribute.get("status") == "missing":
        return None
    return attribute


def _osm_reference(place: JoinedPlace, attribute: Mapping[str, Any]) -> tuple[str, str]:
    """(source, observed_at) d'un attribut OSM : élément source et date des données la plus
    récente parmi ses collectes."""
    provenance = attribute.get("provenance")
    source = provenance.get("source") if isinstance(provenance, Mapping) else None
    collections = provenance.get("collections") if isinstance(provenance, Mapping) else None
    dates = [
        c["osm_data_as_of"]
        for c in collections or ()
        if isinstance(c, Mapping) and isinstance(c.get("osm_data_as_of"), str)
    ]
    if not isinstance(source, str) or not dates:
        raise EnrichValueError(
            f"{place.place_id} : provenance OSM absente ou incomplète "
            f"pour « {attribute.get('tag')} »"
        )
    return source, max(dates)


def _text(attribute: Mapping[str, Any]) -> str:
    return str(attribute.get("value") if attribute.get("value") is not None else attribute["raw"])


# ---------------------------------------------------------------------------
# Coût et durée
# ---------------------------------------------------------------------------


def _category(place: JoinedPlace, categories: CategoriesConfig) -> Category | None:
    try:
        return categories.get(place.category)
    except KeyError:
        return None


def _missing(basis: str) -> ProvenancedValue:
    return ProvenancedValue(None, "missing", None, basis, None, None)


def _unknown_category(place: JoinedPlace) -> ValueWarning:
    return ValueWarning(
        "unknown_category",
        f"catégorie « {place.category} » absente de categories.yaml : aucune valeur par défaut",
    )


def _estimated_cost(category: Category | None, place: JoinedPlace, reason: str) -> ProvenancedValue:
    if category is None:
        return _missing(f"{reason} ; aucun défaut pour la catégorie « {place.category} »")
    return ProvenancedValue(
        category.estimated_defaults.cost_mad.quantize(CENT),
        "present",
        "estimated",
        f"{reason} ; défaut de la catégorie {category.code} (estimation, pas un prix officiel)",
        CATEGORIES_SOURCE,
        None,
    )


def cost_value(
    place: JoinedPlace, categories: CategoriesConfig
) -> tuple[ProvenancedValue, tuple[ValueWarning, ...]]:
    """Coût d'entrée en MAD et avertissements (voir les règles en tête de module)."""
    warnings: list[ValueWarning] = []
    category = _category(place, categories)
    fee = _attribute(place, "fee")
    charge = _attribute(place, "charge")

    for name, attribute in (("fee", fee), ("charge", charge)):
        if attribute is not None and attribute.get("alternatives"):
            warnings.append(
                ValueWarning(
                    "conflicting_alternatives",
                    f"valeurs divergentes pour {name} après fusion : valeur retenue par E3 "
                    f"« {_text(attribute)} »",
                )
            )

    fee_value: str | None = None
    if fee is not None:
        if fee.get("status") == "present":
            fee_value = _text(fee).strip().lower()
            if fee_value not in {"yes", "no"}:
                warnings.append(
                    ValueWarning("fee_unrecognized", f"valeur fee=« {_text(fee)} » non interprétée")
                )
        else:
            warnings.append(ValueWarning("fee_invalid", "tag fee invalide d'après E3, ignoré"))

    amount: Decimal | None = None
    if charge is not None:
        raw_charge = _text(charge)
        if charge.get("status") == "present":
            amount = parse_charge(raw_charge)
        if amount is None:
            warnings.append(
                ValueWarning(
                    "charge_unusable",
                    f"charge=« {raw_charge} » inexploitable (montant unique en dirhams attendu ; "
                    "aucune conversion ni interprétation)",
                )
            )

    value: ProvenancedValue
    if amount is not None and charge is not None:
        if fee_value == "no" and amount > 0:
            warnings.append(
                ValueWarning(
                    "fee_charge_conflict",
                    f"fee=no contredit charge=« {_text(charge)} » : aucun des deux n'est retenu",
                )
            )
            value = _estimated_cost(category, place, "conflit entre fee=no et charge")
        else:
            source, observed_at = _osm_reference(place, charge)
            consistent = " (cohérent avec fee=no)" if fee_value == "no" else ""
            value = ProvenancedValue(
                amount,
                "present",
                "osm",
                f"tag charge={_text(charge)}{consistent}",
                source,
                observed_at,
            )
    elif fee_value == "no" and fee is not None:
        source, observed_at = _osm_reference(place, fee)
        value = ProvenancedValue(
            Decimal(0).quantize(CENT),
            "present",
            "osm",
            "tag fee=no (entrée gratuite)",
            source,
            observed_at,
        )
    elif fee_value == "yes":
        value = _estimated_cost(category, place, "payant (fee=yes), montant inconnu")
        if value.value == 0:
            warnings.append(
                ValueWarning(
                    "fee_yes_zero_estimate",
                    f"lieu payant (fee=yes) mais le coût par défaut de la catégorie "
                    f"{place.category} vaut 0 MAD : estimation conservée, à vérifier",
                )
            )
    else:
        value = _estimated_cost(category, place, "aucun tag de coût OSM exploitable")

    if category is None:
        warnings.append(_unknown_category(place))
    return value, tuple(warnings)


def duration_value(place: JoinedPlace, categories: CategoriesConfig) -> ProvenancedValue:
    """Durée de visite en minutes : toujours le défaut de la catégorie (estimated)."""
    category = _category(place, categories)
    if category is None:
        return _missing(
            f"aucun tag OSM de durée ; aucun défaut pour la catégorie « {place.category} »"
        )
    return ProvenancedValue(
        category.estimated_defaults.visit_duration_min,
        "present",
        "estimated",
        f"aucun tag OSM de durée ; défaut de la catégorie {category.code} (estimation)",
        CATEGORIES_SOURCE,
        None,
    )


def place_values(place: JoinedPlace, categories: CategoriesConfig) -> PlaceValues:
    cost, warnings = cost_value(place, categories)
    return PlaceValues(place.place_id, cost, duration_value(place, categories), warnings)


def compute_values(inputs: EnrichInputs, categories: CategoriesConfig) -> tuple[PlaceValues, ...]:
    """Coût et durée de chaque lieu, dans l'ordre des place_id ; aucun lieu n'est omis."""
    return tuple(place_values(place, categories) for place in inputs.places)
