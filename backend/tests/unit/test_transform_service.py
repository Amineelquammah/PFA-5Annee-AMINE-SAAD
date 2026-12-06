"""Traitement complet d'une collecte de test : conservation, données brutes intactes,
reproductibilité, provenance par lot, rien d'inventé."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from etl.settings import ConfigError
from etl.transform import service
from etl.transform.decisions import REVIEW_DECISIONS_FILE
from etl.transform.output import OUTPUT_FILES
from etl.transform.service import TransformError, run_transform
from tests.unit.transform_helpers import (
    default_config,
    make_raw_run,
    north_of,
    osm_node,
    osm_way,
    place_tags,
)

ALL_REFS = {
    "node/1", "node/2", "node/3", "node/4", "node/5", "node/6", "node/7", "way/8", "area/9",
    "node/10", "node/11", "way/12",
}  # fmt: skip


DAR_CHERIFA = {"tourism": "gallery", "amenity": "restaurant", "name": "Dar Cherifa"}
HOURS = "Mo-Su 12:00-23:00"


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "raw"
    make_raw_run(
        directory,
        {
            "museum": [
                osm_node(1, **place_tags("museum", "Musée de Marrakech")),
                osm_node(2, **DAR_CHERIFA),
            ],
            "restaurant": [
                osm_node(2, **DAR_CHERIFA),
                osm_node(3, **place_tags("restaurant", "O'Paris Go", opening_hours=HOURS)),
                osm_node(4, **place_tags("restaurant", "O'Paris Go", phone="+212 524 00 00 00")),
                osm_node(5, **place_tags("restaurant", None)),
            ],
            "cafe": [
                osm_node(6, **place_tags("cafe", "Vis ta vie")),
                osm_node(7, lat=north_of(20), **place_tags("cafe", "مراكش")),
                {"type": "way", "id": 8, "tags": place_tags("cafe", "Sans centre")},
                {"type": "area", "id": 9, "tags": {}},
                osm_node(10, lat=north_of(20), **place_tags("restaurant", "Vis ta vie")),
            ],
            "garden_park": [
                osm_node(11, **place_tags("garden_park", "Jardin privé", access="no")),
                osm_way(12, lat=31.80, **place_tags("garden_park", "Hors zone")),
            ],
        },
    )  # fmt: skip
    return directory


def transform(raw_dir: Path, tmp_path: Path, **kwargs: Any):
    return run_transform(
        default_config(), raw_dir=raw_dir, processed_dir=tmp_path / "processed", **kwargs
    )


def load(result, filename: str) -> dict[str, Any]:
    return json.loads((result.output_dir / filename).read_text(encoding="utf-8"))


def snapshot(directory: Path) -> dict[str, str]:
    return {
        str(p.relative_to(directory)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


# --- garanties -----------------------------------------------------------------------


def test_every_input_element_appears_exactly_once(raw_dir: Path, tmp_path: Path) -> None:
    result = transform(raw_dir, tmp_path)

    places = load(result, "places.json")["places"]
    rejected = load(result, "rejected.json")["rejected"]
    outputs = [s["ref"] for p in places for s in p["sources"]] + [r["ref"] for r in rejected]
    assert sorted(outputs) == sorted(ALL_REFS)  # chacun exactement une fois
    assert result.report["conservation"] == {
        "unique_elements": 12,
        "rejected": 6,
        "place_sources": 6,
        "ok": True,
    }


def test_raw_data_is_left_untouched(raw_dir: Path, tmp_path: Path) -> None:
    before = snapshot(raw_dir)

    transform(raw_dir, tmp_path)

    assert snapshot(raw_dir) == before


def test_two_runs_produce_byte_identical_outputs(raw_dir: Path, tmp_path: Path) -> None:
    first = transform(raw_dir, tmp_path)
    contents = {name: (first.output_dir / name).read_bytes() for name in OUTPUT_FILES}

    second = transform(raw_dir, tmp_path)

    assert {name: (second.output_dir / name).read_bytes() for name in OUTPUT_FILES} == contents


def test_outputs_are_written_next_to_the_run_id(raw_dir: Path, tmp_path: Path) -> None:
    result = transform(raw_dir, tmp_path)

    assert result.output_dir == tmp_path / "processed" / "20261206T091500Z" / "clean"
    assert sorted(p.name for p in result.output_dir.iterdir()) == sorted(OUTPUT_FILES)


# --- contenu ---------------------------------------------------------------------------


def test_rejections_carry_their_reason(raw_dir: Path, tmp_path: Path) -> None:
    rejected = {
        r["ref"]: r for r in load(transform(raw_dir, tmp_path), "rejected.json")["rejected"]
    }

    assert {ref: r["reason"] for ref, r in rejected.items()} == {
        "node/5": "name_missing",
        "node/7": "name_invalid",
        "way/8": "coord_missing",
        "area/9": "malformed",
        "node/11": "not_accessible",
        "way/12": "outside_area",
    }
    assert rejected["node/11"]["detail"] == "access=no"
    assert rejected["node/5"]["kind"] == "missing"
    assert rejected["node/7"]["kind"] == "invalid"


def test_duplicates_are_merged_or_reported(raw_dir: Path, tmp_path: Path) -> None:
    duplicates = load(transform(raw_dir, tmp_path), "duplicates.json")

    assert [g["members"] for g in duplicates["merged"]] == [["node/3", "node/4"]]
    assert [g["members"] for g in duplicates["ambiguous"]] == [["node/6", "node/10"]]


def test_element_in_two_batches_keeps_the_dates_of_each_batch(
    raw_dir: Path, tmp_path: Path
) -> None:
    places = load(transform(raw_dir, tmp_path), "places.json")["places"]
    dar_cherifa = next(p for p in places if p["place_id"] == "osm:node/2")

    batches = dar_cherifa["sources"][0]["batches"]
    assert [b["batch"] for b in batches] == ["museum", "restaurant"]
    assert batches[0]["retrieved_at"] != batches[1]["retrieved_at"]
    assert batches[0]["osm_data_as_of"] != batches[1]["osm_data_as_of"]
    assert dar_cherifa["attributes"]["website"]["provenance"]["collections"] == batches
    assert (dar_cherifa["category"], dar_cherifa["other_categories"]) == ("museum", ["restaurant"])


def _values(data: Any, key: str) -> list[Any]:
    if isinstance(data, dict):
        return [v for k, v in data.items() if k == key] + [
            x for v in data.values() for x in _values(v, key)
        ]
    if isinstance(data, list):
        return [x for v in data for x in _values(v, key)]
    return []


def test_nothing_is_invented(raw_dir: Path, tmp_path: Path) -> None:
    result = transform(raw_dir, tmp_path)
    places = load(result, "places.json")

    assert set(_values(places, "origin")) == {"osm"}
    text = json.dumps(places)
    for forbidden in ("visit_duration", "cost_mad", "estimated", "assumed"):
        assert forbidden not in text
    paris = next(p for p in places["places"] if p["place_id"] == "osm:node/3")
    assert paris["attributes"]["opening_hours"]["value"] == "Mo-Su 12:00-23:00"
    assert paris["attributes"]["description"]["status"] == "missing"


def test_report_content(raw_dir: Path, tmp_path: Path) -> None:
    report = transform(raw_dir, tmp_path).report

    assert report["counts"]["raw_elements_read"] == 13  # Dar Cherifa lu deux fois
    assert report["counts"]["unique_elements"] == 12
    assert report["counts"]["in_several_batches"] == 1
    assert report["counts"]["merged_groups"] == 1
    assert set(report["rejected_by_reason"]) == {
        "malformed", "coord_missing", "coord_invalid", "outside_area", "not_classifiable",
        "lifecycle", "not_accessible", "name_missing", "name_invalid",
    }  # fmt: skip
    assert report["inputs"]["config_changed_since_collection"] is True
    assert report["inputs"]["area_matches_current_config"] is True
    assert report["inputs"]["batches"]["museum"]["content_sha256"]
    assert report["by_category"]["restaurant"]["places"] == 2  # O'Paris Go fusionné + Vis ta vie
    assert report["attributes_completeness"]["phone"]["present"] == 1
    assert "generated_at" not in json.dumps(report)  # pas de date d'exécution : reproductible


# --- erreurs ---------------------------------------------------------------------------


def test_no_collection(tmp_path: Path) -> None:
    with pytest.raises(TransformError, match="aucune collecte"):
        transform(tmp_path / "vide", tmp_path)


def test_unknown_collection(raw_dir: Path, tmp_path: Path) -> None:
    with pytest.raises(TransformError, match="introuvable"):
        transform(raw_dir, tmp_path, run="20200101T000000Z")


def test_incomplete_collection_is_refused(raw_dir: Path, tmp_path: Path) -> None:
    from etl.extract.raw_store import RawRun

    RawRun.open(raw_dir, "20261206T091500Z").mark_failed("cafe", "q", "HTTP 504")

    with pytest.raises(TransformError, match="incomplète.*cafe"):
        transform(raw_dir, tmp_path)


def test_corrupted_batch_is_refused(raw_dir: Path, tmp_path: Path) -> None:
    (raw_dir / "20261206T091500Z" / "cafe.json").write_bytes(b'{"tronqu')

    with pytest.raises(TransformError, match="cafe.*corrompu"):
        transform(raw_dir, tmp_path)


def test_malformed_review_file_stops_the_run(raw_dir: Path, tmp_path: Path) -> None:
    bad = tmp_path / REVIEW_DECISIONS_FILE
    bad.write_text("version: 1\ndecisions: [", encoding="utf-8")

    with pytest.raises(ConfigError):
        transform(raw_dir, tmp_path, decisions_path=bad)


def test_conservation_failure_stops_before_writing(
    raw_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = service.deduplicate

    def lossy(*args: Any, **kwargs: Any):
        result = real(*args, **kwargs)
        return type(result)(result.places[1:], result.merged, result.ambiguous, result.decisions)

    monkeypatch.setattr(service, "deduplicate", lossy)

    with pytest.raises(TransformError, match="conservation"):
        transform(raw_dir, tmp_path)
    assert not (tmp_path / "processed").exists()
