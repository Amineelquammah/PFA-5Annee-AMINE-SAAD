"""Stockage des réponses brutes Overpass et reprise d'une collecte interrompue.

Organisation (backend/data/raw/, ignoré par Git, persistant sur la machine hôte) :

    data/raw/20261206T091500Z/
    ├── manifest.json     état de chaque lot (une catégorie = un lot)
    ├── museum.json       réponse Overpass, octets EXACTS reçus (jamais réécrite)
    └── ...

Garanties :
  - écritures atomiques (fichier temporaire puis renommage) : une coupure ne laisse jamais
    un fichier à moitié écrit ;
  - empreinte SHA-256 de chaque fichier dans le manifeste : un fichier tronqué ou modifié est
    détecté à la reprise et la catégorie est collectée à nouveau.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from etl.extract.overpass_client import OverpassResponse
from etl.settings import BBox

MANIFEST_NAME = "manifest.json"
MANIFEST_FORMAT_VERSION = 1
RUN_ID_FORMAT = "%Y%m%dT%H%M%SZ"
RUN_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z$")


class RawStoreError(Exception):
    """Collecte introuvable, manifeste illisible ou reprise incohérente."""


class BatchStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class BatchRecord:
    category: str
    status: BatchStatus = BatchStatus.PENDING
    file: str | None = None
    endpoint: str | None = None
    query_sha256: str | None = None
    content_sha256: str | None = None
    element_count: int | None = None
    osm_base_timestamp: str | None = None
    fetched_at: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "status": self.status.value}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BatchRecord:
        return cls(**{**data, "status": BatchStatus(data["status"])})


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)  # renommage atomique


def bbox_to_dict(bbox: BBox) -> dict[str, float]:
    return {"south": bbox.south, "west": bbox.west, "north": bbox.north, "east": bbox.east}


class RawRun:
    """Une collecte : un dossier daté contenant un fichier par catégorie et un manifeste."""

    def __init__(self, directory: Path, manifest: dict[str, Any]) -> None:
        self.directory = directory
        self._manifest = manifest

    # --- création / ouverture -------------------------------------------------

    @classmethod
    def create(
        cls,
        raw_dir: Path,
        *,
        area_name: str,
        bbox: BBox,
        config_sha256: str,
        categories: list[str],
        now: datetime,
    ) -> RawRun:
        run_id = now.strftime(RUN_ID_FORMAT)
        directory = raw_dir / run_id
        try:
            directory.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            raise RawStoreError(f"la collecte {run_id} existe déjà") from None
        manifest = {
            "format_version": MANIFEST_FORMAT_VERSION,
            "run_id": run_id,
            "created_at": now.isoformat(),
            "area": {"name": area_name, "bbox": bbox_to_dict(bbox)},
            "config_sha256": config_sha256,
            "batches": {code: BatchRecord(code).to_dict() for code in categories},
        }
        run = cls(directory, manifest)
        run._save_manifest()
        return run

    @classmethod
    def open(cls, raw_dir: Path, run_id: str) -> RawRun:
        if not RUN_ID_PATTERN.match(run_id):  # empêche aussi toute sortie du dossier raw
            raise RawStoreError(f"identifiant de collecte invalide : {run_id!r}")
        manifest_path = raw_dir / run_id / MANIFEST_NAME
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise RawStoreError(f"collecte introuvable : {raw_dir / run_id}") from None
        except ValueError:
            raise RawStoreError(f"manifeste illisible : {manifest_path}") from None
        if manifest.get("format_version") != MANIFEST_FORMAT_VERSION:
            raise RawStoreError(f"version de manifeste non prise en charge : {manifest_path}")
        return cls(raw_dir / run_id, manifest)

    @staticmethod
    def latest_run_id(raw_dir: Path) -> str | None:
        if not raw_dir.is_dir():
            return None
        run_ids = [
            entry.name
            for entry in raw_dir.iterdir()
            if RUN_ID_PATTERN.match(entry.name) and (entry / MANIFEST_NAME).is_file()
        ]
        # Identifiants horodatés : l'ordre alphabétique est l'ordre chronologique.
        return max(run_ids, default=None)

    # --- consultation ---------------------------------------------------------

    @property
    def run_id(self) -> str:
        return self._manifest["run_id"]

    @property
    def area_bbox(self) -> dict[str, float]:
        return dict(self._manifest["area"]["bbox"])

    @property
    def config_sha256(self) -> str:
        return self._manifest["config_sha256"]

    def batch(self, category: str) -> BatchRecord:
        return BatchRecord.from_dict(self._manifest["batches"][category])

    def batches(self) -> list[BatchRecord]:
        return [BatchRecord.from_dict(data) for data in self._manifest["batches"].values()]

    def batch_path(self, category: str) -> Path:
        return self.directory / f"{category}.json"

    def needs_fetch(self, category: str, query_sha256: str) -> tuple[bool, str]:
        """Indique si le lot doit être (re)collecté, avec la raison."""
        if category not in self._manifest["batches"]:
            return True, "nouvelle catégorie"
        record = self.batch(category)
        if record.status is not BatchStatus.DONE:
            return True, f"statut {record.status.value}"
        if record.query_sha256 != query_sha256:
            return True, "requête modifiée depuis la collecte"
        path = self.batch_path(category)
        if not path.is_file():
            return True, "fichier absent"
        if sha256_bytes(path.read_bytes()) != record.content_sha256:
            return True, "fichier corrompu (empreinte différente)"
        return False, "déjà collecté"

    def read_batch(self, category: str) -> dict[str, Any]:
        """Relit un lot terminé, après vérification de son empreinte."""
        record = self.batch(category)
        if record.status is not BatchStatus.DONE:
            raise RawStoreError(f"lot {category} non terminé ({record.status.value})")
        body = self.batch_path(category).read_bytes()
        if sha256_bytes(body) != record.content_sha256:
            raise RawStoreError(f"lot {category} corrompu (empreinte différente)")
        return json.loads(body)

    # --- modification ---------------------------------------------------------

    def ensure_batches(self, categories: list[str]) -> None:
        """Ajoute les catégories apparues dans la configuration depuis la création."""
        for code in categories:
            self._manifest["batches"].setdefault(code, BatchRecord(code).to_dict())
        self._save_manifest()

    def save_batch(
        self, category: str, response: OverpassResponse, query_sha256: str, fetched_at: datetime
    ) -> BatchRecord:
        path = self.batch_path(category)
        atomic_write_bytes(path, response.body)  # octets exacts : aucune réécriture du JSON
        record = BatchRecord(
            category=category,
            status=BatchStatus.DONE,
            file=path.name,
            endpoint=response.endpoint,
            query_sha256=query_sha256,
            content_sha256=sha256_bytes(response.body),
            element_count=response.element_count,
            osm_base_timestamp=response.osm_base_timestamp,
            fetched_at=fetched_at.isoformat(),
        )
        self._set(record)
        return record

    def mark_failed(self, category: str, query_sha256: str, error: str) -> BatchRecord:
        previous = (
            self.batch(category) if category in self._manifest["batches"] else BatchRecord(category)
        )
        record = replace(
            previous, status=BatchStatus.FAILED, query_sha256=query_sha256, error=error[:1000]
        )
        self._set(record)
        return record

    def _set(self, record: BatchRecord) -> None:
        self._manifest["batches"][record.category] = record.to_dict()
        self._save_manifest()

    def _save_manifest(self) -> None:
        content = json.dumps(self._manifest, indent=2, ensure_ascii=False) + "\n"
        atomic_write_bytes(self.directory / MANIFEST_NAME, content.encode("utf-8"))
