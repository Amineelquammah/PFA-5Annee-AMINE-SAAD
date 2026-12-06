"""Service E4 : entrée E3 intacte, conservation, déterminisme, rapport, erreurs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from etl.hours.service import HoursError, run_hours
from tests.unit.hours_helpers import RUN_ID, place, sample_places, write_places
from tests.unit.transform_helpers import default_config


def run(processed: Path, **kwargs):
    return run_hours(default_config(), processed_dir=processed, **kwargs)


def output(processed: Path, name: str, run_id: str = RUN_ID) -> dict:
    return json.loads((processed / run_id / "hours" / name).read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_input_is_left_untouched_and_every_place_is_kept(tmp_path: Path) -> None:
    source = write_places(tmp_path, sample_places())
    before = digest(source)

    result = run(tmp_path)

    assert digest(source) == before
    assert sorted((source.parent).iterdir()) == [source]  # rien d'écrit dans clean/
    data = output(tmp_path, "places_hours.json")
    assert data["count"] == 8
    assert [p["place_id"] for p in data["places"]] == sorted(p["place_id"] for p in sample_places())
    assert result.report["conservation"] == {"places_in": 8, "places_out": 8, "ok": True}
    assert result.report["inputs"]["places_sha256"] == before


def test_outputs_are_byte_for_byte_reproducible(tmp_path: Path) -> None:
    write_places(tmp_path, sample_places())
    run(tmp_path)
    first = {f.name: f.read_bytes() for f in (tmp_path / RUN_ID / "hours").iterdir()}

    run(tmp_path)

    assert {f.name: f.read_bytes() for f in (tmp_path / RUN_ID / "hours").iterdir()} == first


def test_record_keeps_raw_value_status_and_provenance(tmp_path: Path) -> None:
    alternative = {"tag": "opening_hours", "raw": "Mo-Su 09:00-23:00", "status": "present"}
    write_places(tmp_path, [place(6, "12:00-15:00;19:30-23:00", alternatives=[alternative])])

    run(tmp_path)

    (record,) = output(tmp_path, "places_hours.json")["places"]
    hours = record["opening_hours"]
    assert hours["raw"] == "12:00-15:00;19:30-23:00"
    assert hours["evaluated"] == "12:00-15:00,19:30-23:00"
    assert hours["parse_status"] == "parsed_with_corrections"
    assert hours["hours_status"] == "osm_parsed"
    assert hours["corrections"][0]["name"] == "selectorless_rules_joined"
    assert hours["timezone"] == "Africa/Casablanca"
    assert record["source_attribute"]["provenance"]["source"] == "osm:node/6"
    assert record["source_attribute"]["alternatives"] == [alternative]


def test_missing_hours_get_no_fallback(tmp_path: Path) -> None:
    write_places(tmp_path, [place(2, None, category="museum")])

    result = run(tmp_path)

    (record,) = output(tmp_path, "places_hours.json")["places"]
    assert record["opening_hours"]["hours_status"] == "unknown"
    assert record["opening_hours"]["evaluated"] is None
    assert record["opening_hours"]["weekly"] is None
    assert result.report["inputs"]["fallback_hours_applied"] is False


def test_report_statistics(tmp_path: Path) -> None:
    write_places(tmp_path, sample_places())

    report = run(tmp_path).report

    assert report["counts"] == {
        "places_in": 8,
        "places_out": 8,
        "with_opening_hours_tag": 7,
        "distinct_values": 7,
    }
    assert report["parse_status"] == {
        "parsed": 2,
        "parsed_with_corrections": 2,
        "uninterpretable": 1,
        "invalid_syntax": 2,
        "missing": 1,
    }
    assert report["hours_status"] == {"osm_parsed": 4, "osm_unparsed": 3, "unknown": 1}
    assert report["by_category"]["museum"] == {
        "places": 1, "osm_parsed": 1, "osm_unparsed": 0, "unknown": 0,
    }  # fmt: skip
    assert report["corrections"]["open_end_unknown"] == {
        "places": 1,
        "values": [{"before": "17:00+", "after": "17:00+ unknown"}],
    }
    assert [u["raw"] for u in report["uninterpretable"]] == ["We-Mo"]
    assert sorted(u["raw"] for u in report["invalid_syntax"]) == ["  ", "foo"]
    assert report["features"]["open_end"] == 1
    assert report["features"]["split_shift"] == 1
    assert report["inputs"]["reference_date"] == "2026-12-06"
    assert report["inputs"]["library"]["name"] == "opening-hours-py"


def test_latest_run_is_selected(tmp_path: Path) -> None:
    write_places(tmp_path, [place(1, "24/7")], run_id="20261201T000000Z")
    write_places(tmp_path, [place(1, "24/7"), place(2, None)], run_id=RUN_ID)

    assert run(tmp_path).run_id == RUN_ID
    assert run(tmp_path, run="20261201T000000Z").report["counts"]["places_in"] == 1


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.update(format_version=99), "format"),
        (lambda d: d.update(count=3), "compteur"),
        (lambda d: d["places"].append(d["places"][0]), "compteur"),
        (lambda d: d.update(count=2, places=[d["places"][0], d["places"][0]]), "en double"),
        (lambda d: d["places"][0]["sources"][0]["batches"][0].update(osm_data_as_of=None),
         "osm_data_as_of"),
    ],
)  # fmt: skip
def test_inconsistent_input_is_refused(tmp_path: Path, mutate, message: str) -> None:
    path = write_places(tmp_path, [place(1, "24/7")])
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(HoursError, match=message):
        run(tmp_path)
    assert not (tmp_path / RUN_ID / "hours").exists()


def test_missing_input_is_explained(tmp_path: Path) -> None:
    with pytest.raises(HoursError, match="python -m etl transform"):
        run(tmp_path)
    with pytest.raises(HoursError, match="introuvable"):
        run(tmp_path, run="20990101T000000Z")


def test_unreadable_input(tmp_path: Path) -> None:
    path = write_places(tmp_path, [])
    path.write_text("{pas du json", encoding="utf-8")

    with pytest.raises(HoursError, match="illisible"):
        run(tmp_path)
