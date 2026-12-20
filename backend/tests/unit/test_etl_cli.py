"""Commande python -m etl."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from etl.cli import ASSUMPTION_LABEL, ESTIMATE_LABEL, main
from etl.settings import BACKEND_DIR, load_etl_config


def test_help_lists_config_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])

    assert exc_info.value.code == 0
    assert "config" in capsys.readouterr().out


def test_missing_command_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main([])

    assert exc_info.value.code == 2


def test_config_command_prints_summary(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config"]) == 0

    output = capsys.readouterr().out
    assert "Configuration valide" in output
    assert "Marrakech" in output
    assert "https://overpass-api.de/api/interpreter" in output
    assert "jamais traité comme « fermé »" in output
    for code in load_etl_config().categories.codes:
        assert code in output


def test_summary_names_the_osm_notoriety_proxy_never_popularity(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["config"])
    output = capsys.readouterr().out

    assert "classement = 0.75 x qualité + 0.25 x osm_notoriety_proxy" in output
    assert "qualité minimale 0.35" in output
    assert "indice indirect de notoriété issu d'OpenStreetMap" in output
    # « popularité » n'apparaît que pour dire que l'indice n'en est pas une.
    assert output.count("popularit") == output.count("pas une popularité réelle") == 1


def test_every_default_value_is_labelled_estimate_or_assumption(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["config"])
    output = capsys.readouterr().out

    category_lines = [
        line
        for line in output.splitlines()
        if any(f" {code} " in line for code in load_etl_config().categories.codes)
    ]
    assert len(category_lines) == 9
    for line in category_lines:
        assert line.count(ESTIMATE_LABEL) == 2, line  # durée ET coût
        assert ASSUMPTION_LABEL in line, line  # horaires de repli


def test_invalid_config_dir_returns_error_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["config", "--config-dir", str(tmp_path)]) == 1

    error = capsys.readouterr().err
    assert "Configuration invalide" in error
    assert "pipeline.yaml : fichier introuvable" in error


def test_module_entry_point_runs_as_subprocess() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "etl", "config"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Configuration valide" in result.stdout


def test_summary_states_target_total_as_effective_ceiling(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["config"])
    output = capsys.readouterr().out

    assert "jusqu'à 170 lieux (target_total : plafond effectif, jamais forcé à la hausse)" in output
    assert "alerte sous 100 lieux (min_total)" in output
    assert "max_total 300 = borne de validation de target_total" in output
    assert "restauration (cafe, restaurant) plafonnée à 68 lieux (40%)" in output
    assert "100 à 300 lieux" not in output
