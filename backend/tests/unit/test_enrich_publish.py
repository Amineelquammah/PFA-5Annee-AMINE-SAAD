"""E5.7 : publication groupée des sorties (etl/enrich/publish.py).

Les tests s'exécutent sur tmp_path ; les échecs de renommage et de suppression sont simulés par
monkeypatch. Ils ne remplacent pas le test réel sur le montage 9p (tâche 1 d'E5.7), où un fichier
ouvert bloque le renommage de son dossier (EACCES).
"""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from etl.enrich import publish
from etl.enrich.publish import (
    CATALOGUE_FILE,
    OUTPUT_FILES,
    OUTPUT_SUBDIR,
    PLACES_ENRICHED_FILE,
    PREVIOUS_SUBDIR,
    SELECTION_REPORT_FILE,
    STAGING_SUBDIR,
    PublishError,
    publish_outputs,
    recover_publication,
)

REAL_RENAME = os.rename
REAL_RMTREE = shutil.rmtree


def documents(version: str) -> dict[str, bytes]:
    return {
        name: f'{{"version": "{version}", "file": "{name}"}}\n'.encode() for name in OUTPUT_FILES
    }


def contents(directory: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(directory.iterdir())}


def entries(run_dir: Path) -> list[str]:
    return sorted(p.name for p in run_dir.iterdir())


def make_set(directory: Path, version: str) -> dict[str, bytes]:
    directory.mkdir(parents=True)
    docs = documents(version)
    for name, data in docs.items():
        (directory / name).write_bytes(data)
    return docs


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "20261206T121825Z"
    directory.mkdir()
    (directory / "clean").mkdir()  # sortie E3 voisine : ne doit jamais être touchée
    (directory / "clean" / "places.json").write_bytes(b'{"e3": true}\n')
    return directory


def busy(target: str) -> OSError:
    return PermissionError(errno.EACCES, "Permission denied", target)


def fail_rename(
    monkeypatch: pytest.MonkeyPatch,
    when: Callable[[Path, Path], bool],
    error: OSError | None = None,
) -> list[tuple[str, str]]:
    """Fait échouer os.rename quand `when(source, cible)` est vrai ; renvoie les appels."""
    calls: list[tuple[str, str]] = []

    def fake(source: str | Path, target: str | Path) -> None:
        source, target = Path(source), Path(target)
        calls.append((source.name, target.name))
        if when(source, target):
            raise error or busy(str(source))
        REAL_RENAME(source, target)

    monkeypatch.setattr(os, "rename", fake)
    return calls


def fail_rmtree(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    def fake(path: str | Path, *args: object, **kwargs: object) -> None:
        if Path(path).name == name and not kwargs.get("ignore_errors"):
            raise busy(str(path))
        REAL_RMTREE(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(shutil, "rmtree", fake)


# ---------------------------------------------------------------------------
# Publication normale
# ---------------------------------------------------------------------------


def test_first_publication_without_previous_output(run_dir: Path) -> None:
    docs = documents("v1")

    result = publish_outputs(run_dir, docs)

    assert result.directory == run_dir / OUTPUT_SUBDIR
    assert result.replaced is False
    assert result.recovery == () and result.warnings == ()
    assert contents(run_dir / OUTPUT_SUBDIR) == docs
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


def test_existing_publication_is_replaced(run_dir: Path) -> None:
    publish_outputs(run_dir, documents("v1"))
    new = documents("v2")

    result = publish_outputs(run_dir, new)

    assert result.replaced is True
    assert contents(run_dir / OUTPUT_SUBDIR) == new
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]  # ni staging ni sauvegarde
    assert (run_dir / "clean" / "places.json").read_bytes() == b'{"e3": true}\n'


def test_three_files_are_written_exactly(run_dir: Path) -> None:
    docs = documents("v1")

    publish_outputs(run_dir, docs)

    published = run_dir / OUTPUT_SUBDIR
    assert sorted(p.name for p in published.iterdir()) == sorted(
        [PLACES_ENRICHED_FILE, CATALOGUE_FILE, SELECTION_REPORT_FILE]
    )
    assert all((published / name).read_bytes() == data for name, data in docs.items())


def test_result_reports_sha256_and_sizes(run_dir: Path) -> None:
    docs = documents("v1")

    result = publish_outputs(run_dir, docs)

    assert [f.name for f in result.files] == list(OUTPUT_FILES)
    for item in result.files:
        on_disk = (run_dir / OUTPUT_SUBDIR / item.name).read_bytes()
        assert item.sha256 == hashlib.sha256(on_disk).hexdigest()
        assert item.size == len(docs[item.name])
    assert result.sha256(CATALOGUE_FILE) == hashlib.sha256(docs[CATALOGUE_FILE]).hexdigest()


@pytest.mark.parametrize(
    "docs",
    [
        {PLACES_ENRICHED_FILE: b"{}", CATALOGUE_FILE: b"{}"},
        {**documents("v1"), "extra.json": b"{}"},
        {**documents("v1"), CATALOGUE_FILE: "texte"},
    ],
    ids=["fichier-manquant", "fichier-en-trop", "contenu-non-serialise"],
)
def test_invalid_documents_are_refused_before_any_write(run_dir: Path, docs: dict) -> None:
    with pytest.raises(ValueError):
        publish_outputs(run_dir, docs)

    assert entries(run_dir) == ["clean"]


# ---------------------------------------------------------------------------
# Échecs
# ---------------------------------------------------------------------------


def test_staging_write_failure_keeps_previous_publication(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    written: list[str] = []
    real_write = publish.atomic_write_bytes

    def fake(path: Path, data: bytes) -> None:
        written.append(path.name)
        if len(written) == 2:
            raise OSError(errno.ENOSPC, "No space left on device", str(path))
        real_write(path, data)

    monkeypatch.setattr(publish, "atomic_write_bytes", fake)

    with pytest.raises(PublishError, match=r"écriture du staging .*\(ENOSPC") as exc_info:
        publish_outputs(run_dir, documents("v2"))

    assert exc_info.value.recovery_path is None
    assert contents(run_dir / OUTPUT_SUBDIR) == old
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]  # staging nettoyé


def test_staging_with_wrong_sha256_is_never_published(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    real_write = publish.atomic_write_bytes

    def corrupt(path: Path, data: bytes) -> None:
        real_write(path, data + b" " if path.name == CATALOGUE_FILE else data)

    monkeypatch.setattr(publish, "atomic_write_bytes", corrupt)

    with pytest.raises(PublishError, match="catalogue.json : empreinte SHA-256 différente"):
        publish_outputs(run_dir, documents("v2"))

    assert contents(run_dir / OUTPUT_SUBDIR) == old
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


def test_failure_to_move_old_publication_aside_keeps_it_intact(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Cas du montage 9p : un fichier de enriched/ est ouvert par un autre programme.
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    fail_rename(monkeypatch, lambda source, target: target.name == PREVIOUS_SUBDIR)

    with pytest.raises(PublishError) as exc_info:
        publish_outputs(run_dir, documents("v2"))

    message = str(exc_info.value)
    assert "EACCES" in message and "utilisé par un autre programme" in message
    assert "inchangée" in message
    assert contents(run_dir / OUTPUT_SUBDIR) == old
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


def test_failure_to_install_staging_restores_old_publication(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    calls = fail_rename(
        monkeypatch,
        lambda source, target: source.name == STAGING_SUBDIR and target.name == OUTPUT_SUBDIR,
    )

    with pytest.raises(PublishError, match="restaurée") as exc_info:
        publish_outputs(run_dir, documents("v2"))

    assert exc_info.value.recovery_path is None
    assert calls == [
        (OUTPUT_SUBDIR, PREVIOUS_SUBDIR),
        (STAGING_SUBDIR, OUTPUT_SUBDIR),
        (PREVIOUS_SUBDIR, OUTPUT_SUBDIR),
    ]
    assert contents(run_dir / OUTPUT_SUBDIR) == old
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


def test_failure_to_install_first_publication_leaves_nothing(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_rename(monkeypatch, lambda source, target: target.name == OUTPUT_SUBDIR)

    with pytest.raises(PublishError, match="n'a pas pu être mise en place"):
        publish_outputs(run_dir, documents("v1"))

    assert entries(run_dir) == ["clean"]


def test_failed_restoration_keeps_backup_and_gives_its_path(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    fail_rename(monkeypatch, lambda source, target: target.name == OUTPUT_SUBDIR)

    with pytest.raises(PublishError) as exc_info:
        publish_outputs(run_dir, documents("v2"))

    backup = run_dir / PREVIOUS_SUBDIR
    assert exc_info.value.recovery_path == backup
    message = str(exc_info.value)
    assert str(backup) in message and f"la renommer en {run_dir / OUTPUT_SUBDIR}" in message
    assert contents(backup) == old  # sauvegarde jamais supprimée
    assert entries(run_dir) == [PREVIOUS_SUBDIR, "clean"]


def test_failed_restoration_is_recovered_by_next_publication(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    fail_rename(monkeypatch, lambda source, target: target.name == OUTPUT_SUBDIR)
    with pytest.raises(PublishError):
        publish_outputs(run_dir, documents("v2"))
    monkeypatch.setattr(os, "rename", REAL_RENAME)

    assert recover_publication(run_dir) == (
        f"ancienne publication restaurée depuis {run_dir / PREVIOUS_SUBDIR}",
    )
    assert contents(run_dir / OUTPUT_SUBDIR) == old


def test_published_set_that_fails_verification_is_rolled_back(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")

    def tamper(source: str | Path, target: str | Path) -> None:
        REAL_RENAME(source, target)
        if Path(source).name == STAGING_SUBDIR:
            (Path(target) / SELECTION_REPORT_FILE).write_bytes(b"{}")

    monkeypatch.setattr(os, "rename", tamper)

    with pytest.raises(PublishError, match="non conforme .* restaurée"):
        publish_outputs(run_dir, documents("v2"))

    assert contents(run_dir / OUTPUT_SUBDIR) == old
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


def test_failure_to_delete_backup_keeps_new_publication(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    new = documents("v2")
    fail_rmtree(monkeypatch, PREVIOUS_SUBDIR)

    result = publish_outputs(run_dir, new)

    assert contents(run_dir / OUTPUT_SUBDIR) == new
    assert contents(run_dir / PREVIOUS_SUBDIR) == old
    (warning,) = result.warnings
    assert "non supprimée" in warning and "EACCES" in warning

    monkeypatch.setattr(shutil, "rmtree", REAL_RMTREE)
    following = publish_outputs(run_dir, documents("v3"))
    assert following.recovery == (f"sauvegarde périmée supprimée : {run_dir / PREVIOUS_SUBDIR}",)
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


# ---------------------------------------------------------------------------
# Reprise après interruption
# ---------------------------------------------------------------------------


def test_recovery_with_nothing_to_do(run_dir: Path) -> None:
    make_set(run_dir / OUTPUT_SUBDIR, "v1")

    assert recover_publication(run_dir) == ()
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


def test_recovery_restores_backup_when_output_is_missing(run_dir: Path) -> None:
    # Interruption entre « enriched -> previous » et « staging -> enriched ».
    old = make_set(run_dir / PREVIOUS_SUBDIR, "v1")
    make_set(run_dir / STAGING_SUBDIR, "v2")

    actions = recover_publication(run_dir)

    assert actions == (
        f"ancienne publication restaurée depuis {run_dir / PREVIOUS_SUBDIR}",
        f"staging interrompu supprimé : {run_dir / STAGING_SUBDIR}",
    )
    assert contents(run_dir / OUTPUT_SUBDIR) == old
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


def test_recovery_deletes_backup_when_new_publication_is_complete(run_dir: Path) -> None:
    make_set(run_dir / PREVIOUS_SUBDIR, "v1")
    new = make_set(run_dir / OUTPUT_SUBDIR, "v2")

    assert recover_publication(run_dir) == (
        f"sauvegarde périmée supprimée : {run_dir / PREVIOUS_SUBDIR}",
    )
    assert contents(run_dir / OUTPUT_SUBDIR) == new


def test_recovery_keeps_backup_when_publication_is_incomplete(run_dir: Path) -> None:
    old = make_set(run_dir / PREVIOUS_SUBDIR, "v1")
    make_set(run_dir / OUTPUT_SUBDIR, "v2")
    (run_dir / OUTPUT_SUBDIR / CATALOGUE_FILE).unlink()

    with pytest.raises(PublishError, match="catalogue.json absent") as exc_info:
        recover_publication(run_dir)

    assert exc_info.value.recovery_path == run_dir / PREVIOUS_SUBDIR
    assert contents(run_dir / PREVIOUS_SUBDIR) == old


def test_recovery_removes_leftover_staging(run_dir: Path) -> None:
    published = make_set(run_dir / OUTPUT_SUBDIR, "v1")
    make_set(run_dir / STAGING_SUBDIR, "v2")

    assert recover_publication(run_dir) == (
        f"staging interrompu supprimé : {run_dir / STAGING_SUBDIR}",
    )
    assert contents(run_dir / OUTPUT_SUBDIR) == published


def test_recovery_failure_to_restore_keeps_backup(
    run_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = make_set(run_dir / PREVIOUS_SUBDIR, "v1")
    fail_rename(monkeypatch, lambda source, target: True)

    with pytest.raises(PublishError, match="EACCES") as exc_info:
        recover_publication(run_dir)

    assert exc_info.value.recovery_path == run_dir / PREVIOUS_SUBDIR
    assert contents(run_dir / PREVIOUS_SUBDIR) == old


def test_publication_starts_with_recovery(run_dir: Path) -> None:
    make_set(run_dir / PREVIOUS_SUBDIR, "v1")
    make_set(run_dir / STAGING_SUBDIR, "partiel")
    new = documents("v2")

    result = publish_outputs(run_dir, new)

    assert len(result.recovery) == 2
    assert result.replaced is True  # l'ancienne publication restaurée a été remplacée
    assert contents(run_dir / OUTPUT_SUBDIR) == new
    assert entries(run_dir) == ["clean", OUTPUT_SUBDIR]


# ---------------------------------------------------------------------------
# Fichiers ouverts
# ---------------------------------------------------------------------------


def _open_files_under(directory: Path) -> list[str]:
    opened = []
    for fd in os.listdir("/proc/self/fd"):
        try:
            target = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            continue
        if target.startswith(str(directory)):
            opened.append(target)
    return opened


@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="nécessite /proc (Linux)")
def test_no_file_is_open_during_renames(run_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    publish_outputs(run_dir, documents("v1"))
    with open(run_dir / OUTPUT_SUBDIR / CATALOGUE_FILE, "rb"):  # le détecteur fonctionne
        assert _open_files_under(run_dir) == [str(run_dir / OUTPUT_SUBDIR / CATALOGUE_FILE)]
    seen: list[list[str]] = []

    def checking(source: str | Path, target: str | Path) -> None:
        seen.append(_open_files_under(run_dir))
        REAL_RENAME(source, target)

    monkeypatch.setattr(os, "rename", checking)

    publish_outputs(run_dir, documents("v2"))

    assert len(seen) == 2  # enriched -> previous, staging -> enriched
    assert seen == [[], []]
