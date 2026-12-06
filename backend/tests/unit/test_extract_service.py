"""Orchestration de la collecte : sauvegarde par lot, échec partiel, interruption, reprise."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from etl.extract.elements import load_run_elements
from etl.extract.overpass_client import OverpassResponse, OverpassUnavailableError
from etl.extract.raw_store import BatchStatus, RawRun, RawStoreError
from etl.extract.service import config_fingerprint, run_extraction
from etl.settings import DEFAULT_CONFIG_DIR, BBox, EtlConfig, load_etl_config
from tests.unit.extract_helpers import FakeClient, make_response, node

NOW = datetime(2026, 12, 6, 9, 15, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def config() -> EtlConfig:
    return load_etl_config(DEFAULT_CONFIG_DIR)


def always_ok(call: int, query: str) -> OverpassResponse:
    return make_response([node(call, name=f"Lieu {call}")])


def fail_on(failing_calls: set[int]) -> Callable[[int, str], OverpassResponse]:
    def behaviour(call: int, query: str) -> OverpassResponse:
        if call in failing_calls:
            raise OverpassUnavailableError([])
        return always_ok(call, query)

    return behaviour


def extract(config: EtlConfig, client: FakeClient, raw_dir: Path, **kwargs):
    sleeps: list[float] = []
    report = run_extraction(
        config, client, raw_dir=raw_dir, sleep=sleeps.append, now=lambda: NOW, **kwargs
    )
    return report, sleeps


def test_full_collection_saves_one_batch_per_category(config: EtlConfig, tmp_path: Path) -> None:
    client = FakeClient(always_ok)

    report, sleeps = extract(config, client, tmp_path)

    assert report.complete
    assert len(client.queries) == 9
    assert all(b.status is BatchStatus.DONE for b in report.run.batches())
    assert sorted(p.name for p in report.run.directory.glob("*.json")) == sorted(
        [f"{code}.json" for code in config.categories.codes] + ["manifest.json"]
    )
    # Politesse : une pause entre deux requêtes (8 pauses pour 9 requêtes), aucune avant la 1re.
    assert sleeps == [config.pipeline.overpass.pause_between_queries_s] * 8


def test_categories_are_queried_in_priority_order(config: EtlConfig, tmp_path: Path) -> None:
    client = FakeClient(always_ok)

    extract(config, client, tmp_path)

    assert '["tourism"~"^(museum|gallery)$"]' in client.queries[0]  # priorité 1 : museum
    assert '["amenity"="cafe"]' in client.queries[-1]  # priorité 9 : cafe


def test_failed_category_does_not_stop_the_collection(config: EtlConfig, tmp_path: Path) -> None:
    report, _ = extract(config, FakeClient(fail_on({3})), tmp_path)

    assert not report.complete
    statuses = [b.status for b in report.run.batches()]
    assert statuses.count(BatchStatus.DONE) == 8
    assert statuses.count(BatchStatus.FAILED) == 1
    assert not report.run.batch_path("hammam_spa").exists()  # 3e catégorie : rien d'écrit


def test_resume_fetches_only_missing_batches(config: EtlConfig, tmp_path: Path) -> None:
    first, _ = extract(config, FakeClient(fail_on({3, 7})), tmp_path)
    museum_before = first.run.batch_path("museum").read_bytes()

    resume_client = FakeClient(always_ok)
    second, sleeps = extract(config, resume_client, tmp_path, resume="latest")

    assert second.run.run_id == first.run.run_id
    assert len(resume_client.queries) == 2  # uniquement les 2 lots en échec
    assert second.complete
    assert second.run.batch_path("museum").read_bytes() == museum_before  # lot conservé intact
    assert [r.action for r in second.results].count("skipped") == 7
    assert sleeps == [config.pipeline.overpass.pause_between_queries_s]


def test_interruption_keeps_a_consistent_manifest_and_can_be_resumed(
    config: EtlConfig, tmp_path: Path
) -> None:
    def interrupt_on_third(call: int, query: str) -> OverpassResponse:
        if call == 3:
            raise KeyboardInterrupt
        return always_ok(call, query)

    interrupted, _ = extract(config, FakeClient(interrupt_on_third), tmp_path)

    assert interrupted.interrupted
    reopened = RawRun.open(tmp_path, interrupted.run.run_id)  # manifeste toujours lisible
    statuses = [b.status for b in reopened.batches()]
    assert statuses.count(BatchStatus.DONE) == 2
    assert statuses.count(BatchStatus.PENDING) == 7

    resumed, _ = extract(config, FakeClient(always_ok), tmp_path, resume=interrupted.run.run_id)
    assert resumed.complete


def test_resume_without_existing_collection_is_an_error(config: EtlConfig, tmp_path: Path) -> None:
    with pytest.raises(RawStoreError, match="aucune collecte"):
        extract(config, FakeClient(always_ok), tmp_path, resume="latest")


def test_resume_refuses_a_different_collection_area(config: EtlConfig, tmp_path: Path) -> None:
    first, _ = extract(config, FakeClient(fail_on({1})), tmp_path)
    moved_bbox = BBox(south=31.0, west=-8.5, north=31.5, east=-8.0)
    moved = config.model_copy(
        update={
            "pipeline": config.pipeline.model_copy(
                update={"area": config.pipeline.area.model_copy(update={"bbox": moved_bbox})}
            )
        }
    )

    with pytest.raises(RawStoreError, match="zone de collecte a changé"):
        extract(moved, FakeClient(always_ok), tmp_path, resume=first.run.run_id)


def test_elements_of_a_run_are_merged_on_osm_identifier(config: EtlConfig, tmp_path: Path) -> None:
    # Le même nœud (id 42) renvoyé par toutes les catégories.
    client = FakeClient(lambda call, query: make_response([node(42, name="Même objet")]))
    report, _ = extract(config, client, tmp_path)

    summary = load_run_elements(report.run)

    assert summary.total_raw == 9
    assert len(summary.elements) == 1
    assert len(summary.elements[0].matched_batches) == 9


def test_manifest_records_configuration_fingerprint(config: EtlConfig, tmp_path: Path) -> None:
    report, _ = extract(config, FakeClient(always_ok), tmp_path)

    assert report.run.config_sha256 == config_fingerprint(config)
    assert len(report.run.config_sha256) == 64
