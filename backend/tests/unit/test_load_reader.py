"""E6.2 : lecture et contrôle de la publication E5.7 (etl/load/reader.py, ADR 007).

Publications écrites dans tmp_path par tests/unit/load_helpers.py : jamais backend/data/, jamais
de base de données.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from etl.load.reader import (
    LoadInputError,
    Publication,
    parse_json,
    read_publication,
    resolve_publication,
)
from etl.settings import EtlConfig, load_etl_config
from tests.unit.load_helpers import (
    CURATION_SHA256,
    DECISIONS_SHA256,
    RUN_ID,
    Documents,
    copy_config,
    documents,
    output_dir,
    place_record,
    write_documents,
    write_publication,
)

OLDER_RUN = "20261101T080000Z"
NEWER_RUN = "20261215T090000Z"


@pytest.fixture
def config(tmp_path: Path) -> EtlConfig:
    return copy_config(tmp_path)


@pytest.fixture
def processed(tmp_path: Path) -> Path:
    return tmp_path / "processed"


def read(processed: Path, config: EtlConfig, run: str = "latest") -> Publication:
    return read_publication(processed, run, config.config_dir, config.categories)


def problems_of(processed: Path, config: EtlConfig, run: str = "latest") -> tuple[str, ...]:
    with pytest.raises(LoadInputError) as error:
        read(processed, config, run)
    return error.value.problems


def assert_refused(processed: Path, config: EtlConfig, *fragments: str) -> None:
    problems = problems_of(processed, config)
    for fragment in fragments:
        assert any(fragment in problem for problem in problems), (fragment, problems)


def write_with(processed: Path, config: EtlConfig, change: Any, *, chain: bool = True) -> None:
    """Publication cohérente, puis une seule modification des documents avant écriture."""
    docs = documents(config)
    change(docs)
    write_documents(processed, docs, chain=chain)


# ---------------------------------------------------------------------------
# Publication valide
# ---------------------------------------------------------------------------


def test_valid_publication_is_read_with_the_digests_of_the_bytes_read(
    processed: Path, config: EtlConfig
) -> None:
    run_dir = write_publication(processed, config)
    enriched = output_dir(processed)
    files_before = {path.name: path.read_bytes() for path in enriched.iterdir()}

    publication = read(processed, config)

    assert publication.run_id == RUN_ID
    assert publication.run_dir == run_dir
    sha = {name: hashlib.sha256(content).hexdigest() for name, content in files_before.items()}
    assert publication.catalogue_sha256 == sha["catalogue.json"]
    assert publication.enriched_sha256 == sha["places_enriched.json"]
    categories_yaml = (config.config_dir / "categories.yaml").read_bytes()
    assert publication.categories_sha256 == hashlib.sha256(categories_yaml).hexdigest()
    assert publication.curation_sha256 == CURATION_SHA256
    assert publication.decisions_sha256 == DECISIONS_SHA256
    assert [p["place_id"] for p in publication.places] == [
        "osm:node/1",
        "osm:way/2",
        "osm:relation/14419694301",
    ]
    assert len(publication.enriched_places) == 3 + 9
    assert publication.categories == config.categories
    # Lecture seule : aucun fichier modifié ni ajouté.
    assert {path.name: path.read_bytes() for path in enriched.iterdir()} == files_before


def test_numbers_are_read_unchanged(processed: Path, config: EtlConfig) -> None:
    write_publication(processed, config)

    place = read(processed, config).places[0]

    assert place["scores"]["rank_score"] == 0.521875
    assert type(place["scores"]["rank_score"]) is float
    assert place["values"]["cost_mad"]["value"] == 50
    assert type(place["values"]["cost_mad"]["value"]) is int
    assert place["coordinates"]["lat"] == 31.6258257


def test_null_decisions_digest_is_accepted(processed: Path, config: EtlConfig) -> None:
    def no_decisions(docs: Documents) -> None:
        docs.catalogue["inputs"]["decisions_sha256"] = None

    write_with(processed, config, no_decisions)

    assert read(processed, config).decisions_sha256 is None


# ---------------------------------------------------------------------------
# Résolution de la collecte (D-A) et publication interrompue
# ---------------------------------------------------------------------------


def test_latest_selects_the_most_recent_complete_publication(
    processed: Path, config: EtlConfig
) -> None:
    write_documents(processed, documents(config, run_id=OLDER_RUN))
    write_documents(processed, documents(config, run_id=RUN_ID))
    # Collecte plus récente sans publication complète : ignorée.
    incomplete = output_dir(processed, NEWER_RUN)
    incomplete.mkdir(parents=True)
    (incomplete / "catalogue.json").write_bytes(b"{}")
    (processed / "20261220T000000Z" / "clean").mkdir(parents=True)  # sortie E3 seule

    assert resolve_publication(processed, "latest") == RUN_ID
    assert read(processed, config).run_id == RUN_ID


def test_interrupted_publication_of_a_more_recent_run_is_ignored_by_latest(
    processed: Path, config: EtlConfig
) -> None:
    """D-A : remplacement interrompu (enriched/ absent, sauvegarde présente) sur une collecte
    plus récente ; le contrôle staging/previous ne porte que sur la collecte retenue."""
    write_publication(processed, config)
    (processed / NEWER_RUN / ".enriched.previous").mkdir(parents=True)

    assert read(processed, config).run_id == RUN_ID


def test_explicit_run_is_used(processed: Path, config: EtlConfig) -> None:
    write_documents(processed, documents(config, run_id=OLDER_RUN))
    write_publication(processed, config)

    assert read(processed, config, OLDER_RUN).run_id == OLDER_RUN


def test_no_complete_publication_is_refused(processed: Path, config: EtlConfig) -> None:
    (processed / RUN_ID / "clean").mkdir(parents=True)

    problems = problems_of(processed, config)

    assert "aucune publication E5.7 complète" in problems[0]
    assert "python -m etl enrich" in problems[0]


@pytest.mark.parametrize("run", ["2026-12-06", "20261206T121825", "../20261206T121825Z"])
def test_invalid_run_id_is_refused(processed: Path, config: EtlConfig, run: str) -> None:
    write_publication(processed, config)

    assert "identifiant de collecte invalide" in problems_of(processed, config, run)[0]


def test_explicit_run_without_publication_is_refused(processed: Path, config: EtlConfig) -> None:
    problems = problems_of(processed, config, OLDER_RUN)

    assert len(problems) == 3
    assert all("introuvable" in problem for problem in problems)


@pytest.mark.parametrize("leftover", [".enriched.staging", ".enriched.previous"])
def test_interrupted_publication_of_the_selected_run_is_refused(
    processed: Path, config: EtlConfig, leftover: str
) -> None:
    run_dir = write_publication(processed, config)
    (run_dir / leftover).mkdir()

    problems = problems_of(processed, config)

    assert f"publication E5.7 interrompue ({leftover} présent)" in problems[0]
    assert "relancer `python -m etl enrich`" in problems[0]


# ---------------------------------------------------------------------------
# Fichiers et en-têtes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"{not json", "JSON invalide"),
        (b"[]", "la racine doit être un objet JSON"),
        (b"\xff\xfe", "JSON invalide"),
    ],
)
def test_unreadable_files_are_refused(
    processed: Path, config: EtlConfig, content: bytes, expected: str
) -> None:
    write_publication(processed, config)
    (output_dir(processed) / "selection_report.json").write_bytes(content)

    assert_refused(processed, config, f"selection_report.json : {expected}")


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity", "1e400", "-1e400"])
def test_non_finite_numbers_are_refused(processed: Path, config: EtlConfig, constant: str) -> None:
    """D-B : NaN et infinis refusés, où qu'ils apparaissent (ici dans enriched)."""
    write_publication(processed, config)
    path = output_dir(processed) / "catalogue.json"
    content = path.read_bytes().replace(b'"rank_score": 0.521875', f'"x": {constant}'.encode(), 1)
    assert content != path.read_bytes()
    path.write_bytes(content)

    problems = problems_of(processed, config)

    assert len(problems) == 1
    assert "catalogue.json" in problems[0]
    assert "non fini" in problems[0]


def test_parse_json_keeps_numbers_as_written() -> None:
    data = parse_json(b'{"a": 0.521875, "b": 1, "c": 31.6293595, "d": 1e-05}')

    assert data == {"a": 0.521875, "b": 1, "c": 31.6293595, "d": 1e-05}
    assert [type(v) for v in data.values()] == [float, int, float, float]


@pytest.mark.parametrize(
    "document", ["enriched", "catalogue", "report"], ids=["enriched", "catalogue", "report"]
)
def test_unsupported_format_version_is_refused(
    processed: Path, config: EtlConfig, document: str
) -> None:
    write_with(processed, config, lambda docs: getattr(docs, document).update(format_version=2))

    assert_refused(processed, config, "format_version 2 non pris en charge")


@pytest.mark.parametrize("document", ["enriched", "catalogue", "report"])
def test_run_id_must_match_the_run_directory(
    processed: Path, config: EtlConfig, document: str
) -> None:
    write_with(processed, config, lambda docs: getattr(docs, document).update(run_id=OLDER_RUN))

    assert_refused(processed, config, f"run_id '{OLDER_RUN}' différent de la collecte {RUN_ID}")


@pytest.mark.parametrize(
    ("document", "key", "value", "expected"),
    [
        ("catalogue", "curation_sha256", "abc", "inputs.curation_sha256 mal formé"),
        ("catalogue", "curation_sha256", None, "inputs.curation_sha256 mal formé"),
        ("catalogue", "decisions_sha256", "XYZ", "inputs.decisions_sha256 mal formé"),
        ("enriched", "categories_sha256", None, "inputs.categories_sha256 mal formé"),
    ],
)
def test_malformed_digests_are_refused(
    processed: Path, config: EtlConfig, document: str, key: str, value: Any, expected: str
) -> None:
    write_with(
        processed, config, lambda docs: getattr(docs, document)["inputs"].update({key: value})
    )

    assert_refused(processed, config, expected)


@pytest.mark.parametrize(
    ("document", "key"),
    [("catalogue", "decisions_sha256"), ("enriched", "categories_sha256")],
)
def test_missing_digest_keys_are_refused(
    processed: Path, config: EtlConfig, document: str, key: str
) -> None:
    write_with(processed, config, lambda docs: getattr(docs, document)["inputs"].pop(key))

    assert_refused(processed, config, f"inputs.{key} absent")


# ---------------------------------------------------------------------------
# Chaîne d'empreintes et categories.yaml (D9, D-C)
# ---------------------------------------------------------------------------


def test_catalogue_digest_cited_by_the_report_is_checked(
    processed: Path, config: EtlConfig
) -> None:
    write_publication(processed, config)
    path = output_dir(processed) / "catalogue.json"
    path.write_bytes(path.read_bytes() + b"\n")  # un octet de plus : même contenu JSON

    assert_refused(processed, config, "catalogue.json : SHA-256", "cité par selection_report.json")


def test_enriched_digest_cited_by_the_catalogue_is_checked(
    processed: Path, config: EtlConfig
) -> None:
    docs = documents(config)
    write_documents(processed, docs)
    docs.catalogue["inputs"]["enriched_sha256"] = "0" * 64
    write_documents(processed, docs, chain=False)
    # Rapport rechaîné sur le nouveau catalogue : seul le maillon enriched -> catalogue est faux.
    catalogue = (output_dir(processed) / "catalogue.json").read_bytes()
    docs.report["inputs"]["catalogue_sha256"] = hashlib.sha256(catalogue).hexdigest()
    write_documents(processed, docs, chain=False)

    problems = problems_of(processed, config)

    assert len(problems) == 1
    assert "places_enriched.json : SHA-256" in problems[0]
    assert "cité par catalogue.json (0000" in problems[0]


def test_categories_yaml_changed_since_e5_is_refused(processed: Path, config: EtlConfig) -> None:
    write_publication(processed, config)
    path = config.config_dir / "categories.yaml"
    path.write_bytes(path.read_bytes() + b"# commentaire ajoute apres E5\n")
    reloaded = load_etl_config(config.config_dir)  # modèle identique, octets différents

    with pytest.raises(LoadInputError) as error:
        read_publication(processed, "latest", reloaded.config_dir, reloaded.categories)

    assert "categories.yaml : SHA-256" in error.value.problems[0]
    assert "le fichier a changé depuis E5" in error.value.problems[0]


def test_categories_yaml_changed_since_the_configuration_was_loaded_is_refused(
    processed: Path, config: EtlConfig
) -> None:
    """D-C : configuration revalidée depuis les octets dont l'empreinte est vérifiée."""
    write_publication(processed, config)
    path = config.config_dir / "categories.yaml"
    path.write_bytes(path.read_bytes().replace(b"name_en: Museum", b"name_en: Museums", 1))
    assert b"name_en: Museums" in path.read_bytes()

    problems = problems_of(processed, config)

    assert problems == (
        f"{path} modifié depuis le chargement de la configuration : relancer la commande",
    )


def test_categories_yaml_now_invalid_is_refused(processed: Path, config: EtlConfig) -> None:
    write_publication(processed, config)
    path = config.config_dir / "categories.yaml"
    path.write_bytes(b"version: 2\ncategories: []\n")

    assert "configuration désormais invalide" in problems_of(processed, config)[0]


# ---------------------------------------------------------------------------
# Compteurs annoncés
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: d.catalogue.update(count=4), "catalogue.json : count = 4"),
        (lambda d: d.report["totals"].update(selected=2), "totals.selected = 2"),
        (lambda d: d.enriched.update(count=1), "places_enriched.json : count = 1"),
        (lambda d: d.report["totals"].update(input=13), "totals.input = 13"),
        (
            lambda d: d.report["by_category"][0].update(selected=99),
            "by_category 'museum' selected = 99",
        ),
    ],
    ids=["count", "selected", "enriched-count", "input", "by-category"],
)
def test_inconsistent_announced_counts_are_refused(
    processed: Path, config: EtlConfig, change: Any, expected: str
) -> None:
    def apply(docs: Documents) -> None:
        docs.report["by_category"].sort(key=lambda entry: entry["category"] != "museum")
        change(docs)

    write_with(processed, config, apply)

    assert_refused(processed, config, expected)


def test_absent_announced_counts_are_not_refusals(processed: Path, config: EtlConfig) -> None:
    def remove_counts(docs: Documents) -> None:
        del docs.catalogue["count"], docs.enriched["count"]
        del docs.report["totals"], docs.report["by_category"]

    write_with(processed, config, remove_counts)

    assert len(read(processed, config).places) == 3


# ---------------------------------------------------------------------------
# Lieux du catalogue
# ---------------------------------------------------------------------------


def write_places(processed: Path, config: EtlConfig, places: list[dict[str, Any]]) -> None:
    write_publication(processed, config, places)


def test_duplicated_and_malformed_place_ids_are_refused(processed: Path, config: EtlConfig) -> None:
    places = [place_record(1, rank=1), place_record(1, rank=2), place_record(3, rank=3)]
    places[2]["place_id"] = "osm:node/0003"

    assert_places_refused(
        processed,
        config,
        places,
        "place_id en double (1 : osm:node/1)",
        "lieu 3 (osm:node/0003) : place_id mal formé",
    )


def assert_places_refused(
    processed: Path, config: EtlConfig, places: list[dict[str, Any]], *fragments: str
) -> None:
    write_places(processed, config, places)
    assert_refused(processed, config, *fragments)


@pytest.mark.parametrize(
    ("ranks", "expected"),
    [
        ((1, 1, 3), "rangs en double (1 : 1)"),
        ((1, 2, 4), "rangs hors de 1..3 (1 : 4)"),
        ((0, 1, 2), "rangs manquants dans 1..3 (1 : 3)"),
    ],
)
def test_ranks_must_be_exactly_one_to_n(
    processed: Path, config: EtlConfig, ranks: tuple[int, ...], expected: str
) -> None:
    places = [place_record(i + 1, rank=rank) for i, rank in enumerate(ranks)]

    assert_places_refused(processed, config, places, expected)


@pytest.mark.parametrize(
    ("selection", "expected"),
    [
        ({"rank": 1.0}, "selection.rank doit être un entier (1.0)"),
        ({"rank": True}, "selection.rank doit être un entier (True)"),
        ({"rank_in_category": 0}, "selection.rank_in_category doit être un entier > 0 (0)"),
        ({"rank_in_category": 2.0}, "selection.rank_in_category doit être un entier > 0 (2.0)"),
        ({"phase": "bonus"}, "selection.phase inconnue ('bonus')"),
    ],
)
def test_selection_values_are_checked(
    processed: Path, config: EtlConfig, selection: dict[str, Any], expected: str
) -> None:
    place = place_record(1)
    place["selection"].update(selection)

    assert_places_refused(processed, config, [place], expected)


def test_unknown_category_is_refused(processed: Path, config: EtlConfig) -> None:
    place = place_record(1)
    place["category"] = "casino"
    write_places(processed, config, [place])

    assert_refused(processed, config, "catégorie 'casino' absente de categories.yaml")


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("lat", 90.0000001, "latitude 90.0000001 hors de [-90, 90]"),
        ("lat", -91, "latitude -91 hors de [-90, 90]"),
        ("lon", 180.5, "longitude 180.5 hors de [-180, 180]"),
        ("lon", "7.9", "coordinates.lon doit être nombre ('7.9')"),
        ("lat", True, "coordinates.lat doit être nombre (True)"),
    ],
)
def test_coordinates_are_checked(
    processed: Path, config: EtlConfig, key: str, value: Any, expected: str
) -> None:
    place = place_record(1)
    place["coordinates"][key] = value

    assert_places_refused(processed, config, [place], expected)


@pytest.mark.parametrize(
    "path",
    [
        ("name", "display"),
        ("coordinates", "precision"),
        ("attributes", "street"),
        ("values", "cost_mad"),
        ("values", "opening_hours", "record"),
        ("scores", "rank_score"),
        ("scores", "osm_notoriety_proxy", "score"),
        ("tourism_relevance",),
        ("selection",),
        ("tags",),
    ],
    ids=".".join,
)
def test_required_fields_must_be_present(
    processed: Path, config: EtlConfig, path: tuple[str, ...]
) -> None:
    place = place_record(1)
    parent = place
    for key in path[:-1]:
        parent = parent[key]
    del parent[path[-1]]

    write_places(processed, config, [place])

    problems = problems_of(processed, config)
    assert any(
        f"lieu 1 (osm:node/1) : champ obligatoire absent : {'.'.join(path)}" in problem
        for problem in problems
    ), problems


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        (("name", "display"), "", "name.display doit être texte non vide ('')"),
        (("tags",), {"name": 1}, "tags doit être objet de textes"),
        (("values", "cost_mad", "value"), "50", "values.cost_mad.value doit être nombre ou null"),
        (
            ("values", "visit_duration_min", "value"),
            60.0,
            "values.visit_duration_min.value doit être entier ou null (60.0)",
        ),
        (("scores", "quality"), None, "scores.quality doit être nombre (None)"),
    ],
)
def test_field_types_are_checked(
    processed: Path, config: EtlConfig, path: tuple[str, ...], value: Any, expected: str
) -> None:
    place = place_record(1)
    parent = place
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value

    assert_places_refused(processed, config, [place], expected)


def test_enriched_places_fields_used_by_d8_are_checked(processed: Path, config: EtlConfig) -> None:
    def break_enriched(docs: Documents) -> None:
        del docs.enriched["places"][0]["values"]["assumed_opening_hours"]

    write_with(processed, config, break_enriched)

    assert_refused(
        processed,
        config,
        "places_enriched.json, lieu 1 : champ obligatoire absent : "
        "values.assumed_opening_hours.status",
    )


def test_all_problems_are_reported_together(processed: Path, config: EtlConfig) -> None:
    places = [place_record(1, rank=1), place_record(2, rank=1)]
    places[0]["coordinates"]["lat"] = 100
    places[1]["category"] = "casino"

    write_places(processed, config, places)
    problems = problems_of(processed, config)

    assert len(problems) >= 3
    message = str(LoadInputError(problems))
    assert message.startswith(f"publication invalide ({len(problems)} problème(s))")
