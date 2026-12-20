"""Validation et immuabilité de la configuration du pipeline (sans réseau ni base de données)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from etl.settings import (
    BACKEND_DIR,
    CONFIG_DIR_ENV,
    CONFIG_FILES,
    DEFAULT_CONFIG_DIR,
    ConfigError,
    CurationConfig,
    EtlConfig,
    load_etl_config,
)

ConfigData = dict[str, dict[str, Any]]
Mutator = Callable[[ConfigData], None]


def load_default_data() -> ConfigData:
    return {
        key: yaml.safe_load((DEFAULT_CONFIG_DIR / filename).read_text(encoding="utf-8"))
        for key, filename in CONFIG_FILES.items()
    }


def category(data: ConfigData, code: str) -> dict[str, Any]:
    return next(c for c in data["categories"]["categories"] if c["code"] == code)


@pytest.fixture
def make_config_dir(tmp_path: Path) -> Callable[[Mutator | None], Path]:
    """Copie la configuration livrée dans un dossier temporaire, éventuellement modifiée."""

    def _make(mutate: Mutator | None = None) -> Path:
        data = load_default_data()
        if mutate is not None:
            mutate(data)
        for key, filename in CONFIG_FILES.items():
            (tmp_path / filename).write_text(
                yaml.safe_dump(data[key], allow_unicode=True, sort_keys=False), encoding="utf-8"
            )
        return tmp_path

    return _make


@pytest.fixture
def config() -> EtlConfig:
    return load_etl_config(DEFAULT_CONFIG_DIR)


# ---------------------------------------------------------------------------
# Configuration livrée
# ---------------------------------------------------------------------------


def test_shipped_configuration_is_valid(config: EtlConfig) -> None:
    assert config.pipeline.area.name == "Marrakech"
    assert len(config.categories.categories) == 9
    assert set(config.categories.codes) == set(config.curation.diversity.per_category)


def test_every_default_is_explicitly_marked_as_estimate_or_assumption(config: EtlConfig) -> None:
    for cat in config.categories.categories:
        assert cat.estimated_defaults.status == "estimated", cat.code
        assert cat.fallback_opening_hours.status == "assumed", cat.code


def test_dedup_never_relies_on_proximity_alone(config: EtlConfig) -> None:
    dedup = config.pipeline.dedup
    assert dedup.min_name_similarity >= 0.5
    assert dedup.require_same_category is True


def test_data_paths_are_resolved_inside_backend(config: EtlConfig) -> None:
    assert config.raw_dir == BACKEND_DIR / "data" / "raw"
    assert config.processed_dir == BACKEND_DIR / "data" / "processed"


def test_categories_are_sorted_by_priority_and_accessible_by_code(config: EtlConfig) -> None:
    priorities = [c.priority for c in config.categories.by_priority()]
    assert priorities == sorted(priorities)
    assert config.categories.get("museum").name_en == "Museums & galleries"
    with pytest.raises(KeyError):
        config.categories.get("casino")


# ---------------------------------------------------------------------------
# Sémantique des règles OSM (format documenté dans categories.yaml)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "tags", "expected"),
    [
        pytest.param("museum", {"tourism": "museum"}, True, id="valeur-listée"),
        pytest.param("museum", {"tourism": "hotel"}, False, id="valeur-non-listée"),
        pytest.param("museum", {"amenity": "arts_centre"}, True, id="OU-entre-règles"),
        pytest.param(
            "religious_site", {"amenity": "place_of_worship"}, False, id="ET-condition-manquante"
        ),
        pytest.param(
            "religious_site",
            {"amenity": "place_of_worship", "historic": "yes"},
            True,
            id="étoile-valeur-quelconque",
        ),
        pytest.param("restaurant", {}, False, id="aucun-tag"),
    ],
)
def test_osm_rule_semantics(
    config: EtlConfig, code: str, tags: Mapping[str, str], expected: bool
) -> None:
    assert config.categories.get(code).matches(tags) is expected


# ---------------------------------------------------------------------------
# Immuabilité profonde
# ---------------------------------------------------------------------------


def assert_deeply_immutable(value: Any, path: str = "config") -> None:
    if isinstance(value, BaseModel):
        assert value.model_config.get("frozen") is True, f"{path} n'est pas gelé"
        for name in type(value).model_fields:
            assert_deeply_immutable(getattr(value, name), f"{path}.{name}")
    elif isinstance(value, list | dict | set | bytearray):
        pytest.fail(f"{path} est mutable ({type(value).__name__})")
    elif isinstance(value, Mapping):
        assert isinstance(value, MappingProxyType), f"{path} : mapping non protégé"
        for key, item in value.items():
            assert_deeply_immutable(item, f"{path}[{key!r}]")
    elif isinstance(value, tuple):
        for index, item in enumerate(value):
            assert_deeply_immutable(item, f"{path}[{index}]")


def test_configuration_contains_no_mutable_container(config: EtlConfig) -> None:
    assert_deeply_immutable(config)


def test_attributes_cannot_be_reassigned_at_any_level(config: EtlConfig) -> None:
    with pytest.raises(ValidationError):
        config.pipeline = config.pipeline  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.pipeline.dedup.max_distance_m = 500  # type: ignore[misc]
    with pytest.raises(ValidationError):
        config.categories.categories[0].estimated_defaults.cost_mad = 0  # type: ignore[misc]


def test_nested_collections_cannot_be_modified(config: EtlConfig) -> None:
    with pytest.raises(AttributeError):
        config.pipeline.overpass.endpoints.append("https://x")  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        config.curation.diversity.per_category["casino"] = None  # type: ignore[index]
    with pytest.raises(TypeError):
        del config.curation.diversity.per_category["museum"]  # type: ignore[attr-defined]


def test_source_dictionary_changes_do_not_leak_into_configuration() -> None:
    data = load_default_data()["curation"]
    curation = CurationConfig.model_validate(data)
    data["diversity"]["per_category"]["casino"] = {"min": 1, "target": 1, "max": 1}

    assert "casino" not in curation.diversity.per_category


def test_scoring_parameters_are_exact_decimals(config: EtlConfig) -> None:
    # Le YAML donne des flottants ; la configuration les convertit en Decimal sans artefact binaire.
    curation = config.curation
    assert curation.min_quality == Decimal("0.35")
    assert curation.ranking.quality == Decimal("0.75")
    assert curation.ranking.osm_notoriety_proxy == Decimal("0.25")
    assert all(
        isinstance(value, Decimal) for value in (curation.min_quality, curation.ranking.quality)
    )
    assert curation.ranking.quality + curation.ranking.osm_notoriety_proxy == 1


def test_selection_parameters_follow_adr_006(config: EtlConfig) -> None:
    curation = config.curation
    assert (curation.catalogue.min_total, curation.catalogue.target_total) == (100, 170)
    assert curation.catalogue.max_total == 300
    assert curation.diversity.max_share_per_category == Decimal("0.30")
    assert curation.category_share_cap == 51  # floor(0,30 × 170)
    food = curation.diversity.group_caps.food
    assert food.categories == ("cafe", "restaurant")
    assert food.max_share == Decimal("0.40")
    assert curation.food_cap == 68  # floor(0,40 × 170)
    targets = curation.diversity.per_category
    assert {code: (t.min, t.target, t.max) for code, t in targets.items()} == {
        "museum": (8, 18, 28),
        "religious_site": (3, 3, 10),
        "hammam_spa": (3, 8, 10),
        "monument": (15, 25, 33),
        "garden_park": (5, 12, 18),
        "square_viewpoint": (5, 8, 10),
        "souk_craft": (8, 18, 25),
        "restaurant": (20, 42, 50),
        "cafe": (10, 23, 30),
    }
    assert sum(t.min for t in targets.values()) == 77
    assert sum(t.target for t in targets.values()) == 157


@pytest.mark.parametrize(("quality", "notoriety"), [(0.7, 0.3), (1, 0), (0.8, 0.2), (0.9, 0.1)])
def test_valid_ranking_weights_are_accepted_exactly(
    make_config_dir: Callable[[Mutator | None], Path], quality: float, notoriety: float
) -> None:
    # 0.7 + 0.3 ou 0.9 + 0.1 ne valent pas exactement 1 en flottants ; en Decimal, si.
    weights = {"quality": quality, "osm_notoriety_proxy": notoriety}
    ranking = load_etl_config(make_config_dir(_set("curation.ranking", weights))).curation.ranking

    assert ranking.quality + ranking.osm_notoriety_proxy == 1


# ---------------------------------------------------------------------------
# Résolution du dossier de configuration
# ---------------------------------------------------------------------------


def test_config_dir_from_environment(
    monkeypatch: pytest.MonkeyPatch, make_config_dir: Callable[..., Path]
) -> None:
    directory = make_config_dir()
    monkeypatch.setenv(CONFIG_DIR_ENV, str(directory))

    assert load_etl_config().config_dir == directory


def test_explicit_config_dir_takes_precedence_over_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path / "inexistant"))

    assert load_etl_config(DEFAULT_CONFIG_DIR).config_dir == DEFAULT_CONFIG_DIR


# ---------------------------------------------------------------------------
# Configurations invalides : chaque erreur cite le fichier et le champ
# ---------------------------------------------------------------------------


def _set(path: str, value: Any) -> Mutator:
    """Mutateur générique : _set("pipeline.area.bbox.south", 32)."""

    def mutate(data: ConfigData) -> None:
        *parents, last = path.split(".")
        node: Any = data
        for part in parents:
            node = node[int(part)] if isinstance(node, list) else node[part]
        node[last] = value

    return mutate


def _on_category(code: str, mutate: Callable[[dict[str, Any]], None]) -> Mutator:
    return lambda data: mutate(category(data, code))


def _duplicate_category_code(data: ConfigData) -> None:
    category(data, "cafe")["code"] = "restaurant"


def _remove_curation_target(data: ConfigData) -> None:
    del data["curation"]["diversity"]["per_category"]["cafe"]


def _add_curation_target(data: ConfigData) -> None:
    data["curation"]["diversity"]["per_category"]["casino"] = {"min": 0, "target": 1, "max": 2}


INVALID_CASES = [
    # --- pipeline.yaml ---
    ("bbox-lat-inversée", _set("pipeline.area.bbox.south", 31.8), "pipeline.yaml", "south"),
    ("bbox-lon-inversée", _set("pipeline.area.bbox.west", -7.0), "pipeline.yaml", "west"),
    ("bbox-hors-limites", _set("pipeline.area.bbox.north", 95), "pipeline.yaml", "north"),
    ("aucun-serveur", _set("pipeline.overpass.endpoints", []), "pipeline.yaml", "endpoints"),
    (
        "serveur-http",
        _set("pipeline.overpass.endpoints", ["http://overpass.example/api"]),
        "pipeline.yaml",
        "https://",
    ),
    (
        "serveur-en-double",
        _set("pipeline.overpass.endpoints", ["https://a.example", "https://a.example"]),
        "pipeline.yaml",
        "double",
    ),
    ("backoff-incohérent", _set("pipeline.overpass.backoff_max_s", 1), "pipeline.yaml", "backoff"),
    ("tentatives-négatives", _set("pipeline.overpass.max_retries", -1), "pipeline.yaml", "retries"),
    ("lot-inconnu", _set("pipeline.collection.batch_by", "tile"), "pipeline.yaml", "batch_by"),
    (
        "similarité>1",
        _set("pipeline.dedup.min_name_similarity", 1.5),
        "pipeline.yaml",
        "min_name_similarity",
    ),
    (
        "fusion-sur-proximité-seule",
        _set("pipeline.dedup.min_name_similarity", 0.1),
        "pipeline.yaml",
        "min_name_similarity",
    ),
    ("distance-nulle", _set("pipeline.dedup.max_distance_m", 0), "pipeline.yaml", "max_distance"),
    ("chemin-absolu", _set("pipeline.paths.raw_dir", "/tmp/raw"), "pipeline.yaml", "raw_dir"),
    ("chemin-remontant", _set("pipeline.paths.raw_dir", "../raw"), "pipeline.yaml", "raw_dir"),
    ("champ-inconnu", _set("pipeline.overpass.timeout", 10), "pipeline.yaml", "timeout"),
    ("version-inconnue", _set("pipeline.version", 2), "pipeline.yaml", "version"),
    # --- categories.yaml ---
    ("code-en-double", _duplicate_category_code, "categories.yaml", "double"),
    (
        "code-mal-formé",
        _on_category("cafe", lambda c: c.update(code="Café-Rooftop")),
        "categories.yaml",
        "code",
    ),
    (
        "priorité-en-double",
        _on_category("cafe", lambda c: c.update(priority=1)),
        "categories.yaml",
        "priorités",
    ),
    (
        "catégorie-sans-règle",
        _on_category("cafe", lambda c: c.update(osm_rules=[])),
        "categories.yaml",
        "osm_rules",
    ),
    (
        "règle-sans-condition",
        _on_category("cafe", lambda c: c.update(osm_rules=[{"all": {}}])),
        "categories.yaml",
        "conditions",
    ),
    (
        "opérateur-inconnu",
        _on_category("cafe", lambda c: c.update(osm_rules=[{"any": {"amenity": ["cafe"]}}])),
        "categories.yaml",
        "'all'",
    ),
    (
        "liste-de-valeurs-vide",
        _on_category("cafe", lambda c: c.update(osm_rules=[{"all": {"amenity": []}}])),
        "categories.yaml",
        "vide",
    ),
    (
        "clé-osm-invalide",
        _on_category("cafe", lambda c: c.update(osm_rules=[{"all": {"Amenity Type": ["cafe"]}}])),
        "categories.yaml",
        "key",
    ),
    (
        "durée-nulle",
        _on_category("cafe", lambda c: c["estimated_defaults"].update(visit_duration_min=0)),
        "categories.yaml",
        "visit_duration_min",
    ),
    (
        "coût-négatif",
        _on_category("cafe", lambda c: c["estimated_defaults"].update(cost_mad=-5)),
        "categories.yaml",
        "cost_mad",
    ),
    (
        "estimation-présentée-comme-vérifiée",
        _on_category("cafe", lambda c: c["estimated_defaults"].update(status="verified")),
        "categories.yaml",
        "status",
    ),
    (
        "statut-estimation-absent",
        _on_category("cafe", lambda c: c["estimated_defaults"].pop("status")),
        "categories.yaml",
        "status",
    ),
    (
        "horaires-supposés-présentés-comme-réels",
        _on_category("cafe", lambda c: c["fallback_opening_hours"].update(status="verified")),
        "categories.yaml",
        "status",
    ),
    # --- curation.yaml ---
    ("bornes-catalogue", _set("curation.catalogue.min_total", 500), "curation.yaml", "catalogue"),
    ("qualité>1", _set("curation.min_quality", 1.2), "curation.yaml", "min_quality"),
    ("poids-somme≠1", _set("curation.ranking.quality", 0.9), "curation.yaml", "somme des poids"),
    (
        "poids-qualité<0,70",
        _set("curation.ranking", {"quality": 0.6, "osm_notoriety_proxy": 0.4}),
        "curation.yaml",
        "ranking.quality",
    ),
    (
        "ancienne-clé-popularity",
        _set("curation.ranking", {"quality": 0.75, "popularity": 0.25}),
        "curation.yaml",
        "popularity",
    ),
    (
        "poids-plus-de-6-décimales",
        _set("curation.ranking", {"quality": 0.7500001, "osm_notoriety_proxy": 0.2499999}),
        "curation.yaml",
        "ranking.quality",
    ),
    (
        "min>max-catégorie",
        _set("curation.diversity.per_category.cafe", {"min": 50, "target": 30, "max": 45}),
        "curation.yaml",
        "per_category",
    ),
    (
        # Somme des minimums : 77 - 20 + 250 = 307 > min_total (100).
        "somme-des-minimums",
        _set("curation.diversity.per_category.restaurant", {"min": 250, "target": 250, "max": 250}),
        "curation.yaml",
        "minimums",
    ),
    (
        # 77 minimums > 70 : la somme des minimums doit tenir dans min_total, pas seulement
        # dans max_total (docs/adr/006, D5).
        "somme-des-minimums>min_total",
        _set("curation.catalogue.min_total", 70),
        "curation.yaml",
        "catalogue.min_total (70)",
    ),
    (
        # Objectifs : 157 > 150.
        "somme-des-objectifs",
        _set("curation.catalogue.target_total", 150),
        "curation.yaml",
        "somme des objectifs",
    ),
    (
        # floor(0,25 × 170) = 42 < 50 (restaurant).
        "maximum>part-maximale",
        _set("curation.diversity.max_share_per_category", 0.25),
        "curation.yaml",
        "part maximale par catégorie (42 lieux) : ['restaurant']",
    ),
    (
        # floor(0,35 × 170) = 59 < 42 + 23 = 65.
        "objectifs-food>plafond",
        _set("curation.diversity.group_caps.food.max_share", 0.35),
        "curation.yaml",
        "objectifs de group_caps.food (65) dépasse son plafond (59 lieux)",
    ),
    (
        "food-catégorie-absente",
        _set("curation.diversity.group_caps.food.categories", ["restaurant", "casino"]),
        "curation.yaml",
        "absentes de per_category : ['casino']",
    ),
    (
        "food-catégorie-en-double",
        _set("curation.diversity.group_caps.food.categories", ["cafe", "cafe"]),
        "curation.yaml",
        "en double",
    ),
    (
        "food-sans-catégorie",
        _set("curation.diversity.group_caps.food.categories", []),
        "curation.yaml",
        "categories",
    ),
    (
        "food-part-nulle",
        _set("curation.diversity.group_caps.food.max_share", 0),
        "curation.yaml",
        "max_share",
    ),
    (
        "group_caps-absent",
        lambda data: data["curation"]["diversity"].pop("group_caps"),
        "curation.yaml",
        "group_caps",
    ),
    (
        "groupe-inconnu",
        _set("curation.diversity.group_caps.drinks", {"categories": ["cafe"], "max_share": 0.1}),
        "curation.yaml",
        "drinks",
    ),
    (
        "part-plus-de-6-décimales",
        _set("curation.diversity.max_share_per_category", 0.3000001),
        "curation.yaml",
        "max_share_per_category",
    ),
    # --- cohérence entre fichiers ---
    ("catégorie-sans-objectif", _remove_curation_target, "curation.yaml", "absentes"),
    ("objectif-catégorie-inconnue", _add_curation_target, "curation.yaml", "inconnues"),
]


@pytest.mark.parametrize(
    ("mutate", "expected_file", "expected_fragment"),
    [pytest.param(m, f, frag, id=case_id) for case_id, m, f, frag in INVALID_CASES],
)
def test_invalid_configuration_is_rejected_with_explicit_message(
    make_config_dir: Callable[[Mutator | None], Path],
    mutate: Mutator,
    expected_file: str,
    expected_fragment: str,
) -> None:
    with pytest.raises(ConfigError) as exc_info:
        load_etl_config(make_config_dir(mutate))

    report = "\n".join(exc_info.value.errors).lower()
    assert expected_file in report
    assert expected_fragment.lower() in report


def test_errors_from_several_files_are_reported_together(
    make_config_dir: Callable[[Mutator | None], Path],
) -> None:
    def break_two_files(data: ConfigData) -> None:
        data["pipeline"]["dedup"]["max_distance_m"] = -1
        data["curation"]["min_quality"] = 2

    with pytest.raises(ConfigError) as exc_info:
        load_etl_config(make_config_dir(break_two_files))

    report = "\n".join(exc_info.value.errors)
    assert "pipeline.yaml" in report
    assert "curation.yaml" in report


def test_missing_file_is_reported(make_config_dir: Callable[[Mutator | None], Path]) -> None:
    directory = make_config_dir()
    (directory / "curation.yaml").unlink()

    with pytest.raises(ConfigError, match=r"curation\.yaml : fichier introuvable"):
        load_etl_config(directory)


def test_malformed_yaml_is_reported(make_config_dir: Callable[[Mutator | None], Path]) -> None:
    directory = make_config_dir()
    (directory / "pipeline.yaml").write_text("area: [non fermé\n", encoding="utf-8")

    with pytest.raises(ConfigError, match=r"pipeline\.yaml : YAML invalide"):
        load_etl_config(directory)


def test_yaml_that_is_not_a_mapping_is_reported(
    make_config_dir: Callable[[Mutator | None], Path],
) -> None:
    directory = make_config_dir()
    (directory / "categories.yaml").write_text("- museum\n- cafe\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="dictionnaire"):
        load_etl_config(directory)


def test_unsafe_yaml_tags_are_refused(make_config_dir: Callable[[Mutator | None], Path]) -> None:
    directory = make_config_dir()
    (directory / "pipeline.yaml").write_text(
        "version: !!python/object/apply:os.system ['echo pirate']\n", encoding="utf-8"
    )

    with pytest.raises(ConfigError, match="YAML invalide"):
        load_etl_config(directory)
