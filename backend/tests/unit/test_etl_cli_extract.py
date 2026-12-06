"""Sous-commande `python -m etl extract` (faux client : aucun accès réseau)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from etl.cli import main
from etl.extract import command
from etl.extract.command import EXIT_INCOMPLETE, EXIT_INTERRUPTED
from etl.extract.overpass_client import OverpassResponse, OverpassUnavailableError
from etl.settings import EtlConfig
from tests.unit.extract_helpers import FakeClient, make_response, node


@pytest.fixture
def raw_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirige data/raw vers un dossier temporaire : les tests n'écrivent jamais dans backend/."""
    monkeypatch.setattr(EtlConfig, "raw_dir", property(lambda self: tmp_path))
    return tmp_path


def use_fake_client(
    monkeypatch: pytest.MonkeyPatch, behaviour: Callable[[int, str], OverpassResponse]
) -> FakeClient:
    client = FakeClient(behaviour)

    @contextmanager
    def fake_open(settings) -> Iterator[FakeClient]:
        yield client

    monkeypatch.setattr(command, "open_overpass_client", fake_open)
    monkeypatch.setattr("etl.extract.service.time.sleep", lambda seconds: None)
    return client


def ok(call: int, query: str) -> OverpassResponse:
    return make_response([node(call, name=f"Lieu {call}")])


def test_extract_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["extract", "--help"])

    assert exc_info.value.code == 0
    assert "--resume" in capsys.readouterr().out


def test_extract_collects_and_prints_report(
    raw_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_fake_client(monkeypatch, ok)

    assert main(["extract"]) == 0

    output = capsys.readouterr().out
    assert "9/9 lots terminés" in output
    assert "9 éléments lus, 9 uniques" in output
    assert "Données OSM du : 2026-12-06T08:59:21Z" in output
    assert len(list(raw_dir.glob("*/manifest.json"))) == 1


def test_incomplete_collection_suggests_resume_then_resume_completes(
    raw_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail_second(call: int, query: str) -> OverpassResponse:
        if call == 2:
            raise OverpassUnavailableError([])
        return ok(call, query)

    use_fake_client(monkeypatch, fail_second)
    assert main(["extract"]) == EXIT_INCOMPLETE
    output = capsys.readouterr().out
    assert "8/9 lots terminés" in output
    assert "python -m etl extract --resume" in output

    client = use_fake_client(monkeypatch, ok)
    assert main(["extract", "--resume", "latest"]) == 0
    assert len(client.queries) == 1


def test_interrupted_collection_returns_130(
    raw_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupt(call: int, query: str) -> OverpassResponse:
        raise KeyboardInterrupt

    use_fake_client(monkeypatch, interrupt)

    assert main(["extract"]) == EXIT_INTERRUPTED
    assert "INTERROMPUE" in capsys.readouterr().out


def test_resume_without_collection_returns_error(
    raw_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_fake_client(monkeypatch, ok)

    assert main(["extract", "--resume", "latest"]) == 1
    assert "aucune collecte à reprendre" in capsys.readouterr().err
