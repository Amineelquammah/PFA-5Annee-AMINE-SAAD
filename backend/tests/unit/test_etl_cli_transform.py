"""Sous-commande `python -m etl transform` (dossiers temporaires, rien dans backend/)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from etl.cli import main
from etl.settings import DEFAULT_CONFIG_DIR, EtlConfig
from tests.unit.transform_helpers import make_raw_run, osm_node, place_tags


@pytest.fixture
def dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    raw, processed = tmp_path / "raw", tmp_path / "processed"
    monkeypatch.setattr(EtlConfig, "raw_dir", property(lambda self: raw))
    monkeypatch.setattr(EtlConfig, "processed_dir", property(lambda self: processed))
    return raw, processed


def make_run(raw: Path) -> None:
    make_raw_run(
        raw,
        {
            "restaurant": [
                osm_node(1, **place_tags("restaurant", "O'Paris Go")),
                osm_node(2, **place_tags("restaurant", "O'Paris Go")),
                osm_node(3, **place_tags("restaurant", None)),
            ]
        },
    )


def config_dir_with_decisions(tmp_path: Path, text: str) -> Path:
    directory = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG_DIR, directory)
    (directory / "review_decisions.yaml").write_text(text, encoding="utf-8")
    return directory


def test_transform_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["transform", "--help"])

    assert exc_info.value.code == 0
    assert "--run" in capsys.readouterr().out


def test_transform_prints_summary(
    dirs: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    raw, processed = dirs
    make_run(raw)

    assert main(["transform"]) == 0

    output = capsys.readouterr().out
    assert "3 éléments uniques -> 2 valides, 1 rejetés -> 1 lieux (1 fusions" in output
    assert "name_missing" in output
    assert "Conservation vérifiée : 3 = 1 rejetés + 2 sources de lieux" in output
    assert (processed / "20261206T091500Z" / "clean" / "places.json").is_file()


def test_explicit_run_id(dirs: tuple[Path, Path]) -> None:
    make_run(dirs[0])

    assert main(["transform", "--run", "20261206T091500Z"]) == 0


def test_missing_collection_exits_1(
    dirs: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["transform"]) == 1
    assert "aucune collecte" in capsys.readouterr().err


def test_malformed_review_file_exits_1(
    dirs: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_run(dirs[0])
    config_dir = config_dir_with_decisions(tmp_path, "version: 1\ndecisions: [")

    assert main(["transform", "--config-dir", str(config_dir)]) == 1
    assert "review_decisions.yaml : YAML invalide" in capsys.readouterr().err


def test_obsolete_decision_is_a_warning_not_an_error(
    dirs: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_run(dirs[0])
    config_dir = config_dir_with_decisions(
        tmp_path,
        "version: 1\ndecisions:\n"
        "  - members: [node/1, node/999]\n    action: merge\n    reason: ancien cas\n",
    )

    assert main(["transform", "--config-dir", str(config_dir)]) == 0
    output = capsys.readouterr().out
    assert "AVERTISSEMENT" in output
    assert "node/999" in output
