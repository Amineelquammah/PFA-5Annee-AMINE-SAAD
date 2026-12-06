"""Orchestration de la collecte : une requête par catégorie, sauvegarde immédiate, reprise.

En cas d'échec d'une catégorie, la collecte continue avec les suivantes : les lots déjà
collectés sont conservés et `--resume` ne relancera que ce qui manque.
Un Ctrl+C laisse le manifeste cohérent (toutes les écritures sont atomiques).
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from etl.extract.overpass_client import OverpassError, OverpassResponse
from etl.extract.query_builder import build_category_query, query_sha256
from etl.extract.raw_store import BatchStatus, RawRun, RawStoreError, bbox_to_dict
from etl.settings import CONFIG_FILES, EtlConfig


class Fetcher(Protocol):
    def fetch(self, query: str) -> OverpassResponse: ...


@dataclass(frozen=True)
class BatchResult:
    category: str
    action: str  # "fetched" | "skipped" | "failed"
    detail: str
    element_count: int | None = None
    endpoint: str | None = None


@dataclass(frozen=True)
class ExtractionReport:
    run: RawRun
    results: tuple[BatchResult, ...]
    interrupted: bool = False

    @property
    def complete(self) -> bool:
        return not self.interrupted and all(
            b.status is BatchStatus.DONE for b in self.run.batches()
        )


def config_fingerprint(config: EtlConfig) -> str:
    """Empreinte des fichiers de configuration utilisés (traçabilité de la collecte)."""
    digest = hashlib.sha256()
    for filename in CONFIG_FILES.values():
        digest.update(filename.encode())
        digest.update((config.config_dir / filename).read_bytes())
    return digest.hexdigest()


def _open_run(config: EtlConfig, raw_dir: Path, resume: str | None, now: datetime) -> RawRun:
    codes = [c.code for c in config.categories.by_priority()]
    if resume is None:
        return RawRun.create(
            raw_dir,
            area_name=config.pipeline.area.name,
            bbox=config.pipeline.area.bbox,
            config_sha256=config_fingerprint(config),
            categories=codes,
            now=now,
        )
    run_id = RawRun.latest_run_id(raw_dir) if resume == "latest" else resume
    if run_id is None:
        raise RawStoreError(f"aucune collecte à reprendre dans {raw_dir}")
    run = RawRun.open(raw_dir, run_id)
    if run.area_bbox != bbox_to_dict(config.pipeline.area.bbox):
        raise RawStoreError(
            f"la zone de collecte a changé depuis {run_id} : lancer une nouvelle collecte "
            "plutôt que de mélanger deux zones"
        )
    run.ensure_batches(codes)
    return run


def run_extraction(
    config: EtlConfig,
    client: Fetcher,
    *,
    resume: str | None = None,
    raw_dir: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    log: Callable[[str], None] = lambda message: None,
) -> ExtractionReport:
    """Collecte chaque catégorie ; `raw_dir` remplace config.raw_dir (utilisé par les tests)."""
    pipeline = config.pipeline
    run = _open_run(config, raw_dir or config.raw_dir, resume, now())
    log(f"Collecte {run.run_id} -> {run.directory}")

    results: list[BatchResult] = []
    has_queried = False
    try:
        for category in config.categories.by_priority():
            query = build_category_query(
                category, pipeline.area.bbox, pipeline.overpass.query_timeout_s
            )
            query_hash = query_sha256(query)
            needed, reason = run.needs_fetch(category.code, query_hash)
            if not needed:
                results.append(BatchResult(category.code, "skipped", reason))
                log(f"  {category.code:<17} ignoré ({reason})")
                continue

            if has_queried and pipeline.overpass.pause_between_queries_s > 0:
                sleep(pipeline.overpass.pause_between_queries_s)
            has_queried = True
            log(f"  {category.code:<17} collecte ({reason})...")

            try:
                response = client.fetch(query)
            except OverpassError as exc:
                run.mark_failed(category.code, query_hash, str(exc))
                results.append(BatchResult(category.code, "failed", str(exc)))
                log(f"  {category.code:<17} ÉCHEC : {exc}")
                continue

            record = run.save_batch(category.code, response, query_hash, now())
            results.append(
                BatchResult(
                    category.code,
                    "fetched",
                    "collecté",
                    element_count=record.element_count,
                    endpoint=record.endpoint,
                )
            )
            log(f"  {category.code:<17} {record.element_count} éléments ({record.endpoint})")
    except KeyboardInterrupt:
        return ExtractionReport(run, tuple(results), interrupted=True)

    return ExtractionReport(run, tuple(results))
