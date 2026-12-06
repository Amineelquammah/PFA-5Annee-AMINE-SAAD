"""Sous-commande `python -m etl hours` (dossiers temporaires, rien dans backend/)."""

from __future__ import annotations

from pathlib import Path

import pytest

from etl.cli import main
from etl.settings import EtlConfig
from tests.unit.hours_helpers import RUN_ID, sample_places, write_places


@pytest.fixture
def processed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "processed"
    monkeypatch.setattr(EtlConfig, "processed_dir", property(lambda self: directory))
    return directory


def test_hours_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["hours", "--help"])

    assert exc_info.value.code == 0
    assert "--run" in capsys.readouterr().out


def test_hours_prints_summary(processed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_places(processed, sample_places())

    assert main(["hours"]) == 0

    out = capsys.readouterr().out
    assert "8 lieux, dont 7 avec un tag opening_hours" in out
    assert "'We-Mo' : jours sans heures" in out
    assert "Conservation vérifiée : 8 lieux en entrée, 8 en sortie" in out
    assert "NON appliqués" in out
    assert (processed / RUN_ID / "hours" / "hours_report.json").is_file()


def test_hours_without_e3_output_fails(processed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["hours"]) == 1
    assert "python -m etl transform" in capsys.readouterr().err


def test_hours_with_unknown_run_fails(processed: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_places(processed, sample_places())

    assert main(["hours", "--run", "20990101T000000Z"]) == 1
    assert "introuvable" in capsys.readouterr().err
