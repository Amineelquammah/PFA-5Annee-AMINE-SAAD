from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from etl.extract.raw_store import (
    MANIFEST_NAME,
    BatchStatus,
    RawRun,
    RawStoreError,
    sha256_bytes,
)
from etl.settings import BBox
from tests.unit.extract_helpers import fixture_bytes, make_response, node

BBOX = BBox(south=31.54, west=-8.09, north=31.72, east=-7.88)
NOW = datetime(2026, 12, 6, 9, 15, 0, tzinfo=UTC)
QUERY_HASH = "a" * 64


def create_run(raw_dir: Path, now: datetime = NOW, categories: list[str] | None = None) -> RawRun:
    return RawRun.create(
        raw_dir,
        area_name="Marrakech",
        bbox=BBOX,
        config_sha256="c" * 64,
        categories=categories or ["museum", "monument"],
        now=now,
    )


def test_create_writes_dated_directory_and_manifest(tmp_path: Path) -> None:
    run = create_run(tmp_path)

    assert run.run_id == "20261206T091500Z"
    manifest = json.loads((tmp_path / run.run_id / MANIFEST_NAME).read_text(encoding="utf-8"))
    expected_bbox = {"south": 31.54, "west": -8.09, "north": 31.72, "east": -7.88}
    assert manifest["area"]["bbox"] == expected_bbox
    assert manifest["batches"]["museum"]["status"] == "pending"


def test_creating_the_same_run_twice_is_refused(tmp_path: Path) -> None:
    create_run(tmp_path)
    with pytest.raises(RawStoreError, match="existe déjà"):
        create_run(tmp_path)


def test_saved_batch_is_byte_identical_to_received_response(tmp_path: Path) -> None:
    run = create_run(tmp_path)
    raw = fixture_bytes("museum_ok.json")
    from etl.extract.overpass_client import OverpassResponse

    response = OverpassResponse("https://overpass.test", raw, json.loads(raw))
    record = run.save_batch("museum", response, QUERY_HASH, NOW)

    saved = run.batch_path("museum").read_bytes()
    assert saved == raw
    assert record.content_sha256 == sha256_bytes(raw)
    assert record.element_count == 4
    assert record.osm_base_timestamp == "2026-12-06T08:59:21Z"
    # Métadonnées, éléments et tags conservés intégralement.
    data = json.loads(saved)
    assert set(data) == {"version", "generator", "osm3s", "elements"}
    assert data["elements"][0]["tags"]["wikidata"] == "Q0000001"


def test_no_temporary_file_is_left_behind(tmp_path: Path) -> None:
    run = create_run(tmp_path)
    run.save_batch("museum", make_response([node(1, name="A")]), QUERY_HASH, NOW)

    assert sorted(p.name for p in run.directory.iterdir()) == [MANIFEST_NAME, "museum.json"]


def test_reopened_run_keeps_its_state(tmp_path: Path) -> None:
    run = create_run(tmp_path)
    run.save_batch("museum", make_response(), QUERY_HASH, NOW)
    run.mark_failed("monument", QUERY_HASH, "HTTP 504")

    reopened = RawRun.open(tmp_path, run.run_id)

    assert reopened.batch("museum").status is BatchStatus.DONE
    assert reopened.batch("monument").status is BatchStatus.FAILED
    assert reopened.batch("monument").error == "HTTP 504"


@pytest.mark.parametrize(
    ("setup", "expected_reason"),
    [
        pytest.param(lambda run: None, "statut pending", id="en-attente"),
        pytest.param(
            lambda run: run.mark_failed("museum", QUERY_HASH, "x"), "statut failed", id="échec"
        ),
        pytest.param(
            lambda run: (
                run.save_batch("museum", make_response(), QUERY_HASH, NOW),
                run.batch_path("museum").unlink(),
            ),
            "fichier absent",
            id="fichier-absent",
        ),
        pytest.param(
            lambda run: (
                run.save_batch("museum", make_response([node(1, name="A")]), QUERY_HASH, NOW),
                run.batch_path("museum").write_bytes(b'{"tronqu'),
            ),
            "corrompu",
            id="fichier-tronqué",
        ),
    ],
)
def test_batches_needing_a_new_fetch(tmp_path: Path, setup, expected_reason: str) -> None:
    run = create_run(tmp_path)
    setup(run)

    needed, reason = run.needs_fetch("museum", QUERY_HASH)

    assert needed is True
    assert expected_reason in reason


def test_completed_batch_is_skipped_unless_query_changed(tmp_path: Path) -> None:
    run = create_run(tmp_path)
    run.save_batch("museum", make_response(), QUERY_HASH, NOW)

    assert run.needs_fetch("museum", QUERY_HASH) == (False, "déjà collecté")
    needed, reason = run.needs_fetch("museum", "b" * 64)
    assert needed is True
    assert "requête modifiée" in reason


def test_new_category_is_added_on_resume(tmp_path: Path) -> None:
    run = create_run(tmp_path)

    assert run.needs_fetch("cafe", QUERY_HASH) == (True, "nouvelle catégorie")
    run.ensure_batches(["museum", "monument", "cafe"])
    assert RawRun.open(tmp_path, run.run_id).batch("cafe").status is BatchStatus.PENDING


def test_read_batch_verifies_integrity(tmp_path: Path) -> None:
    run = create_run(tmp_path)
    run.save_batch("museum", make_response([node(1, name="A")]), QUERY_HASH, NOW)

    assert run.read_batch("museum")["elements"][0]["id"] == 1
    with pytest.raises(RawStoreError, match="non terminé"):
        run.read_batch("monument")
    run.batch_path("museum").write_bytes(b"{}")
    with pytest.raises(RawStoreError, match="corrompu"):
        run.read_batch("museum")


def test_latest_run_id_is_the_most_recent_valid_run(tmp_path: Path) -> None:
    assert RawRun.latest_run_id(tmp_path / "absent") is None
    create_run(tmp_path, now=datetime(2026, 12, 1, tzinfo=UTC))
    create_run(tmp_path, now=datetime(2026, 12, 5, tzinfo=UTC))
    (tmp_path / "20991231T000000Z").mkdir()  # sans manifeste : ignoré
    (tmp_path / "notes").mkdir()  # nom non conforme : ignoré

    assert RawRun.latest_run_id(tmp_path) == "20261205T000000Z"


@pytest.mark.parametrize("run_id", ["../etc", "latest", "2026-12-06", ""])
def test_open_rejects_invalid_identifiers(tmp_path: Path, run_id: str) -> None:
    with pytest.raises(RawStoreError, match="invalide"):
        RawRun.open(tmp_path, run_id)


def test_open_reports_missing_or_unreadable_manifest(tmp_path: Path) -> None:
    with pytest.raises(RawStoreError, match="introuvable"):
        RawRun.open(tmp_path, "20261206T091500Z")

    run_dir = tmp_path / "20261206T091500Z"
    run_dir.mkdir()
    (run_dir / MANIFEST_NAME).write_text("pas du json", encoding="utf-8")
    with pytest.raises(RawStoreError, match="illisible"):
        RawRun.open(tmp_path, "20261206T091500Z")

    (run_dir / MANIFEST_NAME).write_text('{"format_version": 99}', encoding="utf-8")
    with pytest.raises(RawStoreError, match="version"):
        RawRun.open(tmp_path, "20261206T091500Z")
