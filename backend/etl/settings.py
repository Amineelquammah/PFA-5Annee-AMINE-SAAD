"""Configuration du pipeline : modèles Pydantic immuables et chargement des fichiers YAML.

Immuabilité garantie à tous les niveaux :
  - chaque modèle est gelé (frozen=True) : aucune réaffectation d'attribut ;
  - les séquences sont des tuples ;
  - les dictionnaires sont des MappingProxyType (vues en lecture seule sur une copie).
Les champs inconnus sont refusés (extra="forbid") : une faute de frappe dans un YAML est détectée.
"""

from __future__ import annotations

import math
import os
from collections import Counter
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent / "config"
CONFIG_DIR_ENV = "ETL_CONFIG_DIR"
CONFIG_FILES: Mapping[str, str] = MappingProxyType(
    {"pipeline": "pipeline.yaml", "categories": "categories.yaml", "curation": "curation.yaml"}
)


class ConfigError(Exception):
    """Configuration absente ou invalide.

    `errors` liste chaque problème sous la forme « fichier : champ : cause ».
    """

    def __init__(self, errors: list[str] | tuple[str, ...]) -> None:
        self.errors = tuple(errors)
        super().__init__("\n".join(self.errors))


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _freeze_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    # Copie puis vue en lecture seule : ni la config ni le dictionnaire source ne peuvent l'altérer.
    return MappingProxyType(dict(value))


def _duplicates(values: list[Any]) -> list[Any]:
    return sorted(value for value, count in Counter(values).items() if count > 1)


# ---------------------------------------------------------------------------
# pipeline.yaml
# ---------------------------------------------------------------------------


class BBox(FrozenModel):
    south: float = Field(ge=-90, le=90)
    west: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)

    @model_validator(mode="after")
    def _check_order(self) -> BBox:
        if self.south >= self.north:
            raise ValueError("south doit être strictement inférieur à north")
        if self.west >= self.east:
            raise ValueError("west doit être strictement inférieur à east")
        return self


class Area(FrozenModel):
    name: str = Field(min_length=1)
    bbox: BBox


def _require_https(url: str) -> str:
    if not url.startswith("https://") or len(url) <= len("https://"):
        raise ValueError(f"URL https:// attendue, reçu : {url!r}")
    return url


HttpsUrl = Annotated[str, AfterValidator(_require_https)]


class OverpassSettings(FrozenModel):
    endpoints: tuple[HttpsUrl, ...] = Field(min_length=1)
    user_agent: str = Field(min_length=3)
    query_timeout_s: int = Field(gt=0, le=900)
    max_retries: int = Field(ge=0, le=10)
    backoff_initial_s: float = Field(gt=0, le=600)
    backoff_max_s: float = Field(gt=0, le=3600)
    pause_between_queries_s: float = Field(ge=0, le=600)

    @field_validator("endpoints")
    @classmethod
    def _unique_endpoints(cls, endpoints: tuple[str, ...]) -> tuple[str, ...]:
        if duplicates := _duplicates(list(endpoints)):
            raise ValueError(f"serveurs en double : {duplicates}")
        return endpoints

    @model_validator(mode="after")
    def _check_backoff(self) -> OverpassSettings:
        if self.backoff_max_s < self.backoff_initial_s:
            raise ValueError("backoff_max_s doit être supérieur ou égal à backoff_initial_s")
        return self


class CollectionSettings(FrozenModel):
    batch_by: Literal["category"]
    resumable: bool


class DedupSettings(FrozenModel):
    max_distance_m: float = Field(gt=0, le=1000)
    # Seuil minimal 0.5 : interdit une configuration qui fusionnerait sur la seule proximité.
    min_name_similarity: float = Field(ge=0.5, le=1)
    require_same_category: bool
    # Zone AMBIGUË (étape E3) : paires signalées pour revue humaine, jamais fusionnées.
    review_name_similarity: float = Field(default=0.70, ge=0.5, le=1)
    review_max_distance_m: float = Field(default=150, gt=0, le=1000)

    @model_validator(mode="after")
    def _check_review_zone(self) -> DedupSettings:
        if self.review_name_similarity > self.min_name_similarity:
            raise ValueError(
                "review_name_similarity doit être inférieur ou égal à min_name_similarity"
            )
        if self.review_max_distance_m < self.max_distance_m:
            raise ValueError("review_max_distance_m doit être supérieur ou égal à max_distance_m")
        return self


class PathsSettings(FrozenModel):
    raw_dir: Path
    processed_dir: Path

    @field_validator("raw_dir", "processed_dir")
    @classmethod
    def _relative_inside_backend(cls, path: Path) -> Path:
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("chemin relatif au dossier backend/ attendu (sans '..')")
        return path


class PipelineConfig(FrozenModel):
    version: Literal[1]
    area: Area
    overpass: OverpassSettings
    collection: CollectionSettings
    dedup: DedupSettings
    paths: PathsSettings


# ---------------------------------------------------------------------------
# categories.yaml
# ---------------------------------------------------------------------------

OSM_KEY_PATTERN = r"^[a-z][a-z0-9_:]*$"
CATEGORY_CODE_PATTERN = r"^[a-z][a-z0-9_]*$"


class OsmCondition(FrozenModel):
    """Condition sur un tag OSM. values=None signifie « tag présent, valeur quelconque » ("*")."""

    key: str = Field(pattern=OSM_KEY_PATTERN)
    values: tuple[Annotated[str, Field(min_length=1)], ...] | None

    @field_validator("values")
    @classmethod
    def _check_values(cls, values: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if values is None:
            return None
        if not values:
            raise ValueError('liste de valeurs vide (utiliser "*" pour accepter toute valeur)')
        if duplicates := _duplicates(list(values)):
            raise ValueError(f"valeurs en double : {duplicates}")
        return values

    def matches(self, tags: Mapping[str, str]) -> bool:
        if self.key not in tags:
            return False
        return self.values is None or tags[self.key] in self.values


class OsmRule(FrozenModel):
    """Règle « all » : toutes les conditions doivent être vraies."""

    conditions: tuple[OsmCondition, ...] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _from_yaml(cls, data: Any) -> Any:
        # Format YAML : {"all": {"tourism": ["museum"], "historic": "*"}}
        if not isinstance(data, Mapping) or "conditions" in data:
            return data
        if "all" not in data:
            raise ValueError("règle invalide : clé 'all' attendue")
        if unexpected := sorted(set(data) - {"all"}):
            raise ValueError(f"opérateur(s) non pris en charge : {unexpected} (disponible : 'all')")
        conditions = data["all"]
        if not isinstance(conditions, Mapping):
            raise ValueError("'all' doit associer chaque tag OSM à une liste de valeurs ou à \"*\"")
        return {
            "conditions": [
                {"key": key, "values": None if values == "*" else values}
                for key, values in conditions.items()
            ]
        }

    def matches(self, tags: Mapping[str, str]) -> bool:
        return all(condition.matches(tags) for condition in self.conditions)


class EstimatedDefaults(FrozenModel):
    """Valeurs ESTIMÉES, utilisées seulement si la donnée réelle manque. Jamais présentées
    comme vérifiées : le statut "estimated" est obligatoire dans le YAML."""

    status: Literal["estimated"]
    visit_duration_min: int = Field(gt=0, le=600)
    cost_mad: Decimal = Field(ge=0, le=10_000, decimal_places=2)


class FallbackOpeningHours(FrozenModel):
    """Horaires SUPPOSÉS (syntaxe OSM), appliqués seulement si les horaires réels sont inconnus,
    comme contrainte souple avec avertissement. Le statut "assumed" est obligatoire.
    La syntaxe sera interprétée par l'analyseur d'horaires (étape E4)."""

    status: Literal["assumed"]
    value: str = Field(min_length=1)


class Category(FrozenModel):
    code: str = Field(pattern=CATEGORY_CODE_PATTERN, max_length=50)
    priority: int = Field(ge=1)
    name_fr: str = Field(min_length=1, max_length=100)
    name_en: str = Field(min_length=1, max_length=100)
    icon: str | None = Field(default=None, max_length=50)
    estimated_defaults: EstimatedDefaults
    fallback_opening_hours: FallbackOpeningHours
    osm_rules: tuple[OsmRule, ...] = Field(min_length=1)

    def matches(self, tags: Mapping[str, str]) -> bool:
        """Vrai si au moins une règle correspond (OU entre les règles)."""
        return any(rule.matches(tags) for rule in self.osm_rules)


class CategoriesConfig(FrozenModel):
    version: Literal[1]
    categories: tuple[Category, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_uniqueness(self) -> CategoriesConfig:
        if duplicates := _duplicates([c.code for c in self.categories]):
            raise ValueError(f"codes de catégorie en double : {duplicates}")
        if duplicates := _duplicates([c.priority for c in self.categories]):
            raise ValueError(f"priorités de catégorie en double : {duplicates}")
        return self

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(c.code for c in self.categories)

    def get(self, code: str) -> Category:
        for category in self.categories:
            if category.code == code:
                return category
        raise KeyError(code)

    def by_priority(self) -> tuple[Category, ...]:
        return tuple(sorted(self.categories, key=lambda c: c.priority))


# ---------------------------------------------------------------------------
# curation.yaml
# ---------------------------------------------------------------------------


class CatalogueSize(FrozenModel):
    min_total: int = Field(gt=0, le=100_000)
    target_total: int = Field(gt=0, le=100_000)
    max_total: int = Field(gt=0, le=100_000)

    @model_validator(mode="after")
    def _check_order(self) -> CatalogueSize:
        if not self.min_total <= self.target_total <= self.max_total:
            raise ValueError("min_total <= target_total <= max_total attendu")
        return self


# Les scores E5 sont des Decimal arrondis à 6 décimales (docs/adr/006, D1 et D2).
SCORE_DECIMAL_PLACES = 6
MIN_QUALITY_WEIGHT = Decimal("0.70")


class RankingWeights(FrozenModel):
    """Poids du score de classement (docs/adr/006, D2).

    osm_notoriety_proxy est un indice indirect de notoriété issu d'OpenStreetMap, pas une
    popularité réelle. La qualité doit dominer : son poids vaut au moins 0,70.
    Les poids sont des Decimal : la somme est vérifiée exactement, sans tolérance.
    """

    quality: Decimal = Field(ge=MIN_QUALITY_WEIGHT, le=1, decimal_places=SCORE_DECIMAL_PLACES)
    osm_notoriety_proxy: Decimal = Field(ge=0, le=1, decimal_places=SCORE_DECIMAL_PLACES)

    @model_validator(mode="after")
    def _check_sum(self) -> RankingWeights:
        if self.quality + self.osm_notoriety_proxy != 1:
            raise ValueError("la somme des poids (quality + osm_notoriety_proxy) doit valoir 1")
        return self


class CategoryTarget(FrozenModel):
    """min et target sont indicatifs ; max est un plafond (diversité)."""

    min: int = Field(ge=0)
    target: int = Field(ge=0)
    max: int = Field(ge=0)

    @model_validator(mode="after")
    def _check_order(self) -> CategoryTarget:
        if not self.min <= self.target <= self.max:
            raise ValueError("min <= target <= max attendu")
        return self


Share = Annotated[Decimal, Field(gt=0, le=1, decimal_places=SCORE_DECIMAL_PLACES)]


class GroupCap(FrozenModel):
    """Plafond d'un groupe de catégories (docs/adr/006, D5) : une LIMITE MAXIMALE, jamais une
    cible. Exemple : restaurants et cafés réunis, au plus 40 % du catalogue."""

    categories: tuple[Annotated[str, Field(pattern=CATEGORY_CODE_PATTERN)], ...] = Field(
        min_length=1
    )
    max_share: Share

    @field_validator("categories")
    @classmethod
    def _unique_categories(cls, categories: tuple[str, ...]) -> tuple[str, ...]:
        if duplicates := _duplicates(list(categories)):
            raise ValueError(f"catégories en double : {duplicates}")
        return tuple(sorted(categories))


class GroupCaps(FrozenModel):
    food: GroupCap


class DiversitySettings(FrozenModel):
    max_share_per_category: Share
    group_caps: GroupCaps
    per_category: Annotated[
        Mapping[str, CategoryTarget], Field(min_length=1), AfterValidator(_freeze_mapping)
    ]


class CurationConfig(FrozenModel):
    version: Literal[1]
    catalogue: CatalogueSize
    min_quality: Decimal = Field(ge=0, le=1, decimal_places=SCORE_DECIMAL_PLACES)
    ranking: RankingWeights
    diversity: DiversitySettings

    @property
    def category_share_cap(self) -> int:
        """Nombre maximal de lieux par catégorie : floor(max_share_per_category × target_total)."""
        return math.floor(self.diversity.max_share_per_category * self.catalogue.target_total)

    @property
    def food_cap(self) -> int:
        """Nombre maximal de lieux du groupe food : floor(max_share × target_total)."""
        return math.floor(self.diversity.group_caps.food.max_share * self.catalogue.target_total)

    @model_validator(mode="after")
    def _check_quotas_fit(self) -> CurationConfig:
        """Cohérence D5 (docs/adr/006) : les quotas doivent pouvoir être respectés ensemble."""
        targets = self.diversity.per_category
        catalogue = self.catalogue
        problems = []
        total_min = sum(t.min for t in targets.values())
        if total_min > catalogue.min_total:
            problems.append(
                f"la somme des minimums par catégorie ({total_min}) dépasse "
                f"catalogue.min_total ({catalogue.min_total})"
            )
        total_target = sum(t.target for t in targets.values())
        if total_target > catalogue.target_total:
            problems.append(
                f"la somme des objectifs par catégorie ({total_target}) dépasse "
                f"catalogue.target_total ({catalogue.target_total})"
            )
        if over := sorted(code for code, t in targets.items() if t.max > self.category_share_cap):
            problems.append(
                f"maximum supérieur à la part maximale par catégorie "
                f"({self.category_share_cap} lieux) : {over}"
            )
        food = self.diversity.group_caps.food
        if unknown := sorted(set(food.categories) - set(targets)):
            problems.append(f"group_caps.food : catégories absentes de per_category : {unknown}")
        food_target = sum(targets[c].target for c in food.categories if c in targets)
        if food_target > self.food_cap:
            problems.append(
                f"la somme des objectifs de group_caps.food ({food_target}) dépasse son "
                f"plafond ({self.food_cap} lieux)"
            )
        if problems:
            raise ValueError(" ; ".join(problems))
        return self


# ---------------------------------------------------------------------------
# Configuration complète
# ---------------------------------------------------------------------------


class EtlConfig(FrozenModel):
    config_dir: Path
    pipeline: PipelineConfig
    categories: CategoriesConfig
    curation: CurationConfig

    @model_validator(mode="after")
    def _check_cross_file_consistency(self) -> EtlConfig:
        codes = set(self.categories.codes)
        targets = set(self.curation.diversity.per_category)
        problems = []
        if missing := sorted(codes - targets):
            problems.append(f"catégories absentes de diversity.per_category : {missing}")
        if unknown := sorted(targets - codes):
            problems.append(f"catégories inconnues dans diversity.per_category : {unknown}")
        if problems:
            raise ValueError(" ; ".join(problems))
        return self

    @property
    def raw_dir(self) -> Path:
        return BACKEND_DIR / self.pipeline.paths.raw_dir

    @property
    def processed_dir(self) -> Path:
        return BACKEND_DIR / self.pipeline.paths.processed_dir


# ---------------------------------------------------------------------------
# Chargement
# ---------------------------------------------------------------------------

_SECTION_MODELS: Mapping[str, type[FrozenModel]] = MappingProxyType(
    {"pipeline": PipelineConfig, "categories": CategoriesConfig, "curation": CurationConfig}
)


def resolve_config_dir(config_dir: Path | None = None) -> Path:
    """Priorité : argument explicite, puis variable ETL_CONFIG_DIR, puis etl/config."""
    if config_dir is not None:
        return Path(config_dir)
    from_env = os.environ.get(CONFIG_DIR_ENV)
    return Path(from_env) if from_env else DEFAULT_CONFIG_DIR


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError([f"{path.name} : fichier introuvable ({path})"]) from None
    try:
        data = yaml.safe_load(text)  # safe_load : aucun objet Python arbitraire n'est construit
    except yaml.YAMLError as exc:
        detail = " ".join(str(exc).split())
        raise ConfigError([f"{path.name} : YAML invalide ({detail})"]) from None
    if not isinstance(data, dict):
        raise ConfigError([f"{path.name} : le contenu doit être un dictionnaire YAML"])
    return data


def _format_validation_error(source: str, exc: ValidationError) -> list[str]:
    messages = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "(racine)"
        message = error["msg"].removeprefix("Value error, ")
        messages.append(f"{source} : {location} : {message}")
    return messages


def load_etl_config(config_dir: Path | None = None) -> EtlConfig:
    """Charge et valide les trois fichiers. Lève ConfigError avec la liste de tous les problèmes."""
    directory = resolve_config_dir(config_dir)
    errors: list[str] = []

    raw: dict[str, dict[str, Any]] = {}
    for key, filename in CONFIG_FILES.items():
        try:
            raw[key] = _read_yaml(directory / filename)
        except ConfigError as exc:
            errors.extend(exc.errors)
    if errors:
        raise ConfigError(errors)

    sections: dict[str, FrozenModel] = {}
    for key, model in _SECTION_MODELS.items():
        try:
            sections[key] = model.model_validate(raw[key])
        except ValidationError as exc:
            errors.extend(_format_validation_error(CONFIG_FILES[key], exc))
    if errors:
        raise ConfigError(errors)

    try:
        return EtlConfig(config_dir=directory, **sections)
    except ValidationError as exc:
        source = f"{CONFIG_FILES['categories']} + {CONFIG_FILES['curation']}"
        raise ConfigError(_format_validation_error(source, exc)) from None
