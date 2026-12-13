"""E5.1 : lecture, validation et rapprochement des sorties E3/E4 (fichiers temporaires isolés)."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from etl.enrich.inputs import EnrichInputError, load_inputs, resolve_run, to_place_id
from tests.unit.enrich_helpers import (
    RUN_ID,
    clean_place,
    group,
    hours_record,
    input_path,
    pid,
    ref,
    sample_documents,
    write_inputs,
)

Documents = dict[str, dict[str, Any]]


def digests(paths: dict[str, Path]) -> dict[str, str]:
    return {role: hashlib.sha256(path.read_bytes()).hexdigest() for role, path in paths.items()}


def mutated(mutate: Callable[[Documents], None]) -> Documents:
    documents = sample_documents()
    mutate(documents)
    return documents


def problems_of(tmp_path: Path, documents: Documents) -> str:
    write_inputs(tmp_path, documents)
    with pytest.raises(EnrichInputError) as excinfo:
        load_inputs(tmp_path, RUN_ID)
    return str(excinfo.value)


# ---------------------------------------------------------------------------
# Chargement valide et rapprochement
# ---------------------------------------------------------------------------


def test_valid_inputs_are_loaded(tmp_path: Path) -> None:
    paths = write_inputs(tmp_path)

    inputs = load_inputs(tmp_path, RUN_ID)

    assert inputs.run_id == RUN_ID
    assert [(f.role, f.path) for f in inputs.files] == list(paths.items())
    assert {f.role: f.sha256 for f in inputs.files} == digests(paths)
    assert inputs.place_ids() == (pid(1), pid(2), pid(3), pid(4), pid(5, "way"))


def test_hours_are_joined_by_place_id_whatever_the_file_order(tmp_path: Path) -> None:
    documents = sample_documents()
    write_inputs(tmp_path, documents)

    inputs = load_inputs(tmp_path, RUN_ID)

    for place in inputs.places:
        assert place.hours["place_id"] == place.place_id == place.place["place_id"]
        assert place.hours["category"] == place.category == place.place["category"]
    assert inputs.get(pid(4)).hours["opening_hours"]["raw"] == "Mo-Su 08:00-20:00"
    assert inputs.get(pid(3)).hours["opening_hours"]["hours_status"] == "osm_unparsed"
    assert inputs.get(pid(5, "way")).hours["opening_hours"]["hours_status"] == "unknown"


def test_records_are_kept_exactly_as_read(tmp_path: Path) -> None:
    documents = sample_documents()
    write_inputs(tmp_path, documents)

    inputs = load_inputs(tmp_path, RUN_ID)

    clean_by_id = {p["place_id"]: p for p in documents["clean_places"]["places"]}
    hours_by_id = {h["place_id"]: h for h in documents["places_hours"]["places"]}
    for place in inputs.places:
        assert place.place == clean_by_id[place.place_id]
        assert place.hours == hours_by_id[place.place_id]


def test_unknown_place_id_raises_key_error(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    with pytest.raises(KeyError):
        load_inputs(tmp_path, RUN_ID).get(pid(999))


def test_osm_references_are_converted_to_place_ids() -> None:
    assert to_place_id("node/1") == "osm:node/1"
    assert to_place_id("relation/7487205") == "osm:relation/7487205"


# ---------------------------------------------------------------------------
# Groupes de doublons
# ---------------------------------------------------------------------------


def test_ambiguous_groups_are_preserved(tmp_path: Path) -> None:
    documents = sample_documents()
    write_inputs(tmp_path, documents)

    inputs = load_inputs(tmp_path, RUN_ID)

    first = f"ambiguous:{pid(1)}+{pid(2)}"
    second = f"ambiguous:{pid(2)}+{pid(3)}"
    assert [g.group_id for g in inputs.ambiguous_groups] == [first, second]
    group_one = inputs.ambiguous_groups[0]
    assert group_one.members == (pid(1), pid(2))
    assert group_one.primary is None
    assert group_one.decided_by == "auto"
    assert group_one.reasons == ("noms similaires",)
    assert group_one.record == documents["duplicates"]["ambiguous"][0]  # pairs compris
    # Un lieu peut appartenir à plusieurs groupes ambigus.
    assert inputs.get(pid(2)).ambiguous_group_ids == (first, second)
    assert inputs.get(pid(3)).ambiguous_group_ids == (second,)
    assert inputs.get(pid(4)).ambiguous_group_ids == ()
    assert inputs.ambiguous_members() == {pid(1), pid(2), pid(3)}


def test_merged_groups_are_preserved(tmp_path: Path) -> None:
    write_inputs(tmp_path)

    inputs = load_inputs(tmp_path, RUN_ID)

    (merged,) = inputs.merged_groups
    assert merged.group_id == f"merge:{pid(1)}+{pid(9)}"
    assert merged.members == (pid(1), pid(9))
    assert merged.primary == pid(1)
    # Le lieu retenu porte le groupe ; le membre absorbé n'est pas un lieu.
    assert inputs.get(pid(1)).merged_group_id == merged.group_id
    assert inputs.get(pid(1)).ambiguous_group_ids == (f"ambiguous:{pid(1)}+{pid(2)}",)
    assert inputs.get(pid(2)).merged_group_id is None
    assert pid(9) not in inputs.place_ids()


# ---------------------------------------------------------------------------
# Conservation
# ---------------------------------------------------------------------------


def test_no_place_is_lost_and_inputs_are_untouched(tmp_path: Path) -> None:
    documents = sample_documents()
    paths = write_inputs(tmp_path, documents)
    before = digests(paths)
    original = copy.deepcopy(documents)

    inputs = load_inputs(tmp_path, RUN_ID)

    clean_ids = sorted(p["place_id"] for p in documents["clean_places"]["places"])
    assert list(inputs.place_ids()) == clean_ids
    assert len(inputs.places) == documents["clean_places"]["count"]
    assert digests(paths) == before
    assert json.loads(paths["clean_places"].read_text(encoding="utf-8")) == original["clean_places"]
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == [
        "duplicates.json",
        "places.json",
        "places_hours.json",
    ]


def test_loading_is_deterministic(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    assert load_inputs(tmp_path, RUN_ID) == load_inputs(tmp_path, RUN_ID)


# ---------------------------------------------------------------------------
# Collecte
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["clean_places", "duplicates", "places_hours"])
def test_inputs_from_another_collection_are_refused(tmp_path: Path, role: str) -> None:
    other = "20261207T080000Z"
    message = problems_of(tmp_path, mutated(lambda d: d[role].update(run_id=other)))
    assert "même collecte" in message
    assert other in message


def test_run_id_must_match_the_directory(tmp_path: Path) -> None:
    documents = sample_documents()
    write_inputs(tmp_path, documents, run_id="20261207T080000Z")
    with pytest.raises(EnrichInputError, match="même collecte"):
        load_inputs(tmp_path, "20261207T080000Z")


def test_latest_run_is_resolved(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    write_inputs(tmp_path, run_id="20261207T080000Z")
    (tmp_path / "pas-une-collecte" / "clean").mkdir(parents=True)
    (tmp_path / "pas-une-collecte" / "clean" / "places.json").write_text("{}", encoding="utf-8")

    assert resolve_run(tmp_path, "latest") == "20261207T080000Z"
    assert resolve_run(tmp_path, RUN_ID) == RUN_ID


@pytest.mark.parametrize("run", ["../autre", "2026", ""])
def test_invalid_run_id_is_refused(tmp_path: Path, run: str) -> None:
    with pytest.raises(EnrichInputError, match="identifiant de collecte invalide"):
        resolve_run(tmp_path, run)


def test_no_collection_is_explained(tmp_path: Path) -> None:
    with pytest.raises(EnrichInputError, match="aucune sortie E3"):
        load_inputs(tmp_path)


# ---------------------------------------------------------------------------
# Fichiers absents, illisibles, JSON invalide
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["clean_places", "duplicates", "places_hours"])
def test_missing_file_is_reported(tmp_path: Path, role: str) -> None:
    paths = write_inputs(tmp_path)
    paths[role].unlink()

    with pytest.raises(EnrichInputError) as excinfo:
        load_inputs(tmp_path, RUN_ID)

    assert excinfo.value.problems == (f"{paths[role]} introuvable",)


def test_all_missing_files_are_reported_together(tmp_path: Path) -> None:
    write_inputs(tmp_path, {"clean_places": sample_documents()["clean_places"]})
    with pytest.raises(EnrichInputError) as excinfo:
        load_inputs(tmp_path, RUN_ID)
    assert len(excinfo.value.problems) == 2


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b'{"format_version": 1,', "JSON invalide"),
        (b"\xff\xfe pas de l'UTF-8", "JSON invalide"),
        (b"[]", "la racine doit être un objet JSON"),
    ],
)
def test_unreadable_json_is_reported(tmp_path: Path, content: bytes, message: str) -> None:
    write_inputs(tmp_path)
    input_path(tmp_path, "places_hours").write_bytes(content)
    with pytest.raises(EnrichInputError, match=message):
        load_inputs(tmp_path, RUN_ID)


def test_directory_instead_of_file_is_reported(tmp_path: Path) -> None:
    paths = write_inputs(tmp_path)
    paths["duplicates"].unlink()
    paths["duplicates"].mkdir()
    with pytest.raises(EnrichInputError, match="illisible"):
        load_inputs(tmp_path, RUN_ID)


# ---------------------------------------------------------------------------
# Structure incorrecte (aucune valeur par défaut substituée)
# ---------------------------------------------------------------------------


def _del(path: list[Any]) -> Callable[[Documents], None]:
    def mutate(documents: Documents) -> None:
        target: Any = documents
        for key in path[:-1]:
            target = target[key]
        del target[path[-1]]

    return mutate


def _set(path: list[Any], value: Any) -> Callable[[Documents], None]:
    def mutate(documents: Documents) -> None:
        target: Any = documents
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    return mutate


CLEAN = ["clean_places", "places", 0]
HOURS = ["places_hours", "places", 0]
AMBIGUOUS = ["duplicates", "ambiguous", 0]
MERGED = ["duplicates", "merged", 0]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_set(["clean_places", "format_version"], 2), "format_version 2 non pris en charge"),
        (_set(["places_hours", "format_version"], True), "format_version True"),
        (_del(["duplicates", "run_id"]), "run_id None absent ou invalide"),
        (_set(["clean_places", "count"], 4), "count=4 incohérent avec 5 lieux"),
        (_del(["places_hours", "count"]), "count=None"),
        (_set(["clean_places", "places"], {}), "liste « places » absente"),
        (_del(["duplicates", "ambiguous"]), "liste « ambiguous » absente"),
        (_set(CLEAN, "lieu"), "le lieu doit être un objet JSON"),
        (_set([*CLEAN, "place_id"], "node/1"), "place_id 'node/1' absent ou invalide"),
        (_del([*CLEAN, "category"]), "category absente"),
        (_set([*CLEAN, "name", "display"], " "), "name.display absent"),
        (_set([*CLEAN, "coordinates", "lat"], "31.6"), "coordinates.lat/lon"),
        (_del([*CLEAN, "attributes"]), "« attributes » absent"),
        (_set([*CLEAN, "sources"], {}), "« sources » absent"),
        (_del([*CLEAN, "warnings"]), "« warnings » absent"),
        (_del([*HOURS, "opening_hours"]), "opening_hours absent"),
        (_set([*HOURS, "opening_hours", "hours_status"], "open"), "hours_status 'open' inconnu"),
        (_set([*HOURS, "opening_hours", "parse_status"], "ok"), "parse_status 'ok' inconnu"),
        (
            _set([*HOURS, "opening_hours", "hours_status"], "osm_parsed"),
            "incohérent avec parse_status 'missing'",
        ),
        (_set([*AMBIGUOUS, "outcome"], "merge"), "attendu 'ambiguous'"),
        (_set([*AMBIGUOUS, "members"], ["node/2"]), "au moins 2 références"),
        (_set([*AMBIGUOUS, "members"], ["osm:node/2", "node/3"]), "au moins 2 références"),
        (_set([*AMBIGUOUS, "members"], ["node/2", "node/2"]), "membre cité deux fois"),
        (_set([*AMBIGUOUS, "primary"], "node/2"), "primary doit être null"),
        (_set([*MERGED, "primary"], "node/5"), "primary 'node/5' absent des membres"),
        (_del([*MERGED, "decided_by"]), "decided_by absent"),
        (_set([*MERGED, "reasons"], "proches"), "reasons doit être une liste"),
        (_del([*AMBIGUOUS, "pairs"]), "pairs absent"),
    ],
)
def test_incorrect_structure_is_refused(
    tmp_path: Path, mutate: Callable[[Documents], None], message: str
) -> None:
    assert message in problems_of(tmp_path, mutated(mutate))


def test_all_structure_problems_are_reported_together(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        del documents["clean_places"]["places"][0]["category"]
        documents["places_hours"]["places"][1]["opening_hours"]["hours_status"] = "open"

    write_inputs(tmp_path, mutated(mutate))
    with pytest.raises(EnrichInputError) as excinfo:
        load_inputs(tmp_path, RUN_ID)
    assert len(excinfo.value.problems) == 2


# ---------------------------------------------------------------------------
# Rapprochement incohérent
# ---------------------------------------------------------------------------


def test_duplicated_place_id_in_clean_places_is_refused(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        documents["clean_places"]["places"].append(clean_place(2))
        documents["clean_places"]["count"] = 6

    assert f"places.json : place_id en double, 1 : {pid(2)}" in problems_of(
        tmp_path, mutated(mutate)
    )


def test_duplicated_place_id_in_hours_is_refused(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        documents["places_hours"]["places"].append(hours_record(4, category="cafe"))
        documents["places_hours"]["count"] = 6

    assert f"places_hours.json : place_id en double, 1 : {pid(4)}" in problems_of(
        tmp_path, mutated(mutate)
    )


def test_place_without_hours_is_refused(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        documents["places_hours"]["places"].pop(0)  # way/5
        documents["places_hours"]["count"] = 4

    message = problems_of(tmp_path, mutated(mutate))
    assert f"lieux E3 sans horaires E4, 1 : {pid(5, 'way')}" in message


def test_hours_without_place_are_refused(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        documents["places_hours"]["places"].append(hours_record(42))
        documents["places_hours"]["count"] = 6

    assert f"horaires E4 sans lieu E3, 1 : {pid(42)}" in problems_of(tmp_path, mutated(mutate))


def test_diverging_category_is_refused(tmp_path: Path) -> None:
    message = problems_of(tmp_path, mutated(_set([*HOURS, "category"], "museum")))
    assert f"catégorie différente entre E3 et E4, 1 : {pid(5, 'way')} (monument / museum)" in (
        message
    )


def test_long_lists_are_truncated_but_counted(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        extra = [hours_record(100 + i) for i in range(12)]
        documents["places_hours"]["places"] += extra
        documents["places_hours"]["count"] = 17

    message = problems_of(tmp_path, mutated(mutate))
    assert "horaires E4 sans lieu E3, 12 : " in message
    assert "(et 2 autre(s))" in message


def test_ambiguous_member_missing_from_places_is_refused(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        documents["duplicates"]["ambiguous"].append(group("ambiguous", [ref(4), ref(77)]))

    assert "membres absents des lieux E3 ['osm:node/77']" in problems_of(tmp_path, mutated(mutate))


def test_duplicated_group_is_refused(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        documents["duplicates"]["ambiguous"].append(group("ambiguous", [ref(3), ref(2)]))

    assert "groupe ambiguous en double" in problems_of(tmp_path, mutated(mutate))


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            _set(MERGED, group("merge", [ref(8), ref(9)], primary=ref(8))),
            "lieu retenu osm:node/8 absent",
        ),
        (
            _set(MERGED, group("merge", [ref(1), ref(2)], primary=ref(1))),
            "osm:node/2 existe encore comme lieu",
        ),
        (
            _set([*CLEAN, "sources"], [{"ref": "node/1", "role": "primary"}]),
            "osm:node/9 absent des sources de osm:node/1",
        ),
    ],
)
def test_inconsistent_merged_group_is_refused(
    tmp_path: Path, mutate: Callable[[Documents], None], message: str
) -> None:
    assert message in problems_of(tmp_path, mutated(mutate))


def test_place_retained_by_two_merges_is_refused(tmp_path: Path) -> None:
    def mutate(documents: Documents) -> None:
        documents["clean_places"]["places"][0] = clean_place(1, merged=(ref(9), ref(8)))
        documents["duplicates"]["merged"].append(group("merge", [ref(1), ref(8)], primary=ref(1)))

    assert "lieu retenu de plusieurs groupes fusionnés" in problems_of(tmp_path, mutated(mutate))


def test_failed_loading_leaves_inputs_untouched(tmp_path: Path) -> None:
    paths = write_inputs(tmp_path, mutated(_set([*HOURS, "category"], "museum")))
    before = digests(paths)
    with pytest.raises(EnrichInputError):
        load_inputs(tmp_path, RUN_ID)
    assert digests(paths) == before
