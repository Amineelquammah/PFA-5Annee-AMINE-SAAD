"""Sous-commande `python -m etl enrich` (dossiers temporaires, rien dans backend/)."""

from __future__ import annotations

import dataclasses
import errno
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from etl.cli import main
from etl.enrich import command
from etl.enrich.selection import QuotaShortfall
from etl.enrich.service import run_enrich
from etl.settings import DEFAULT_CONFIG_DIR, EtlConfig, load_etl_config
from tests.unit.enrich_helpers import RUN_ID, write_inputs
from tests.unit.test_enrich_service import sample_inputs

LATER_RUN = "20261207T080000Z"
OUTPUT_FILES = ("places_enriched.json", "catalogue.json", "selection_report.json")


@pytest.fixture
def processed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "processed"
    monkeypatch.setattr(EtlConfig, "processed_dir", property(lambda self: directory))
    write_inputs(directory, sample_inputs())
    return directory


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    """Copie de etl/config : les tests peuvent la modifier sans toucher au dépôt."""
    directory = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG_DIR, directory)
    return directory


def enrich(config_dir: Path, *extra: str) -> int:
    return main(["enrich", "--config-dir", str(config_dir), *extra])


def entries(processed: Path, run_id: str = RUN_ID) -> list[str]:
    return sorted(p.name for p in (processed / run_id).iterdir())


def test_enrich_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["enrich", "--help"])

    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert "--run RUN_ID|latest" in out and "--config-dir DOSSIER" in out
    assert "--dry-run" not in out


def test_enrich_is_listed_in_main_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])

    assert "enrich" in capsys.readouterr().out


def test_unknown_option_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["enrich", "--dry-run"])

    assert exc_info.value.code == 2
    assert "unrecognized arguments: --dry-run" in capsys.readouterr().err


def test_enrich_with_explicit_run(
    processed: Path, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_inputs(processed, sample_inputs(LATER_RUN), run_id=LATER_RUN)

    assert enrich(config_dir, "--run", RUN_ID) == 0

    assert f"collecte {RUN_ID}" in capsys.readouterr().out
    assert entries(processed) == ["clean", "enriched", "hours"]
    assert entries(processed, LATER_RUN) == ["clean", "hours"]


def test_enrich_resolves_latest(
    processed: Path, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_inputs(processed, sample_inputs(LATER_RUN), run_id=LATER_RUN)

    assert enrich(config_dir) == 0

    assert f"collecte {LATER_RUN}" in capsys.readouterr().out
    assert entries(processed, LATER_RUN) == ["clean", "enriched", "hours"]
    assert entries(processed) == ["clean", "hours"]


def test_enrich_prints_summary(
    processed: Path, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert enrich(config_dir) == 0

    captured = capsys.readouterr()
    out = captured.out
    assert captured.err == ""
    assert "6 lieux enrichis, 6 candidats, 5 lieux sélectionnés (plafond 170)" in out
    assert "Candidats écartés : 1 bloqué(s) par ambiguïté, 0 retiré(s) par le plafond" in out
    assert "  museum                    2        2  18 (8-28)           below_min" in out
    assert "  restaurant                2        1  42 (20-50)          below_min" in out
    assert "Phases : minimum 5, target 0, fill 0" in out
    assert "Restauration (cafe, restaurant) : 2 lieux, part 40.0% (plafond 68, 40%)" in out
    assert "Alertes : below_min_total" in out
    assert "Minimums impossibles :" in out
    assert "    museum            2/8 (not_enough_candidates, 2 candidat(s) disponible(s))" in out
    assert "Objectifs non atteints" not in out  # aucun dans ce jeu : rien n'est affiché


def test_enrich_prints_output_paths(
    processed: Path, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert enrich(config_dir) == 0

    out = capsys.readouterr().out
    output_dir = processed / RUN_ID / "enriched"
    assert f"Sorties : {output_dir}" in out
    for name in OUTPUT_FILES:
        assert (output_dir / name).is_file()
        assert f"    {name}" in out
    assert out.count("sha256 ") == 3


def test_enrich_prints_recovery_warnings(
    processed: Path, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert enrich(config_dir) == 0
    previous = processed / RUN_ID / ".enriched.previous"
    os.rename(processed / RUN_ID / "enriched", previous)  # publication interrompue
    capsys.readouterr()

    assert enrich(config_dir) == 0

    out = capsys.readouterr().out
    assert "Avertissements :" in out
    assert f"    - ancienne publication restaurée depuis {previous}" in out


def test_enrich_without_warnings_prints_none(
    processed: Path, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert enrich(config_dir) == 0

    assert "Avertissements" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("missing", "fragment"),
    [("clean/places.json", "places.json"), ("hours/places_hours.json", "places_hours.json")],
    ids=["E3-absent", "E4-absent"],
)
def test_enrich_with_missing_input_fails(
    processed: Path,
    config_dir: Path,
    capsys: pytest.CaptureFixture[str],
    missing: str,
    fragment: str,
) -> None:
    (processed / RUN_ID / missing).unlink()

    assert enrich(config_dir, "--run", RUN_ID) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("Erreur : entrées E5 invalides")
    assert fragment in captured.err
    assert "Traceback" not in captured.err
    assert entries(processed) == ["clean", "hours"]


def test_enrich_without_any_collection_fails(
    tmp_path: Path,
    config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(EtlConfig, "processed_dir", property(lambda self: tmp_path / "vide"))

    assert enrich(config_dir) == 1

    assert "python -m etl transform" in capsys.readouterr().err


def test_enrich_with_invalid_decisions_fails(
    processed: Path, config_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (config_dir / "catalogue_decisions.yaml").write_text(
        "version: 1\ndecisions:\n  - action: exclude\n", encoding="utf-8"
    )

    assert enrich(config_dir) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("Décisions de catalogue invalides :\n  - ")
    assert "catalogue_decisions.yaml" in captured.err
    assert "Traceback" not in captured.err
    assert entries(processed) == ["clean", "hours"]


def test_invalid_configuration_fails_before_any_processing(
    processed: Path,
    config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(command, "run_enrich", lambda *a, **k: calls.append(a))
    (config_dir / "curation.yaml").write_text("version: 1\n", encoding="utf-8")

    assert enrich(config_dir) == 1

    captured = capsys.readouterr()
    assert captured.err.startswith("Configuration invalide :\n  - curation.yaml")
    assert calls == []
    assert entries(processed) == ["clean", "hours"]


def test_missing_config_dir_fails(
    processed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert enrich(tmp_path / "absent") == 1

    assert "pipeline.yaml : fichier introuvable" in capsys.readouterr().err
    assert entries(processed) == ["clean", "hours"]


def test_enrich_publication_failure(
    processed: Path,
    config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert enrich(config_dir) == 0
    output = processed / RUN_ID / "enriched"
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    capsys.readouterr()
    real_rename = os.rename

    def busy(source: Any, target: Any) -> None:
        if Path(target).name == ".enriched.previous":
            raise PermissionError(errno.EACCES, "Permission denied", str(source))
        real_rename(source, target)

    monkeypatch.setattr(os, "rename", busy)

    assert enrich(config_dir) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("Erreur : publication : ")
    assert "EACCES" in captured.err
    assert "Traceback" not in captured.err
    assert {p.name: p.read_bytes() for p in output.iterdir()} == before


def test_failed_recovery_prints_manual_recovery_path(
    processed: Path,
    config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    backup = processed / RUN_ID / ".enriched.previous"
    backup.mkdir()
    for name in OUTPUT_FILES:
        (backup / name).write_bytes(b"{}\n")

    def busy(source: Any, target: Any) -> None:
        raise PermissionError(errno.EACCES, "Permission denied", str(source))

    monkeypatch.setattr(os, "rename", busy)

    assert enrich(config_dir) == 1

    err = capsys.readouterr().err
    assert err.startswith("Erreur : reprise : ")
    assert f"  Récupération manuelle : {backup}\n" in err
    assert sorted(p.name for p in backup.iterdir()) == sorted(OUTPUT_FILES)


def test_unexpected_errors_are_not_hidden(
    processed: Path, config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def bug(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("bogue")

    monkeypatch.setattr(command, "run_enrich", bug)

    with pytest.raises(RuntimeError, match="bogue"):
        enrich(config_dir)


def test_report_lists_unmet_targets_and_quiet_selection(processed: Path, config_dir: Path) -> None:
    result = run_enrich(load_etl_config(config_dir))
    unmet = QuotaShortfall("museum", 18, 12, 12, "not_enough_candidates")
    selection = dataclasses.replace(
        result.selection, alerts=(), impossible_quotas=(), unmet_targets=(unmet,)
    )

    text = command.format_enrich_report(dataclasses.replace(result, selection=selection))
    assert "Objectifs non atteints :\n    museum            12/18 (not_enough_candidates" in text
    assert "Alertes" not in text and "Minimums impossibles" not in text

    quiet = dataclasses.replace(selection, unmet_targets=())
    text = command.format_enrich_report(dataclasses.replace(result, selection=quiet))
    assert "  Aucune alerte ni quota non atteint" in text
