"""Fichier review_decisions.yaml : validation et seuils de la zone ambiguë."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from etl.settings import DEFAULT_CONFIG_DIR, ConfigError, DedupSettings
from etl.transform.decisions import REVIEW_DECISIONS_FILE, load_review_decisions


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / REVIEW_DECISIONS_FILE
    path.write_text(text, encoding="utf-8")
    return path


def test_shipped_file_contains_the_validated_decisions() -> None:
    """Revue humaine des fusions de la collecte 20261206T121825Z : deux fusions annulées."""
    decisions = load_review_decisions(DEFAULT_CONFIG_DIR / REVIEW_DECISIONS_FILE)

    assert decisions.version == 1
    assert [(d.members, d.action) for d in decisions.decisions] == [
        (("node/11418290170", "node/11418291869"), "keep_separate"),  # Fish Restaurant
        (("node/11705006969", "node/11705006970"), "keep_separate"),  # Pensee
    ]
    assert all(d.reason for d in decisions.decisions)


def test_missing_file_means_no_decision(tmp_path: Path) -> None:
    assert load_review_decisions(tmp_path / "absent.yaml").decisions == ()


def test_valid_decisions_are_loaded_with_sorted_members(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "version: 1\ndecisions:\n"
        "  - members: [way/2, node/1]\n    action: merge\n    reason: même lieu\n"
        "  - members: [node/3, node/4]\n    action: keep_separate\n    reason: deux lieux\n",
    )

    first, second = load_review_decisions(path).decisions

    assert first.members == ("node/1", "way/2")
    assert (first.action, second.action) == ("merge", "keep_separate")


def test_null_decisions_means_no_decision(tmp_path: Path) -> None:
    assert load_review_decisions(write(tmp_path, "version: 1\ndecisions:\n")).decisions == ()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        pytest.param("version: 1\ndecisions: [", "YAML invalide", id="yaml-cassé"),
        pytest.param("- a\n- b\n", "dictionnaire", id="pas-un-dictionnaire"),
        pytest.param("version: 2\ndecisions: []\n", "version", id="version-inconnue"),
        pytest.param(
            "version: 1\ndecisions:\n  - members: [node/abc, node/1]\n"
            "    action: merge\n    reason: test\n",
            "référence OSM invalide",
            id="référence-invalide",
        ),
        pytest.param(
            "version: 1\ndecisions:\n  - members: [node/1]\n    action: merge\n    reason: test\n",
            "members",
            id="un-seul-membre",
        ),
        pytest.param(
            "version: 1\ndecisions:\n  - members: [node/1, node/1]\n"
            "    action: merge\n    reason: test\n",
            "deux fois",
            id="membre-répété",
        ),
        pytest.param(
            "version: 1\ndecisions:\n  - members: [node/1, node/2]\n"
            "    action: delete\n    reason: test\n",
            "action",
            id="action-inconnue",
        ),
        pytest.param(
            "version: 1\ndecisions:\n"
            "  - members: [node/1, node/2]\n    action: merge\n    reason: test\n"
            "  - members: [node/2, node/1]\n    action: keep_separate\n    reason: test\n",
            "en double",
            id="décision-en-double",
        ),
    ],
)
def test_malformed_file_is_a_blocking_error(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError) as exc_info:
        load_review_decisions(write(tmp_path, text))

    assert message in str(exc_info.value)
    assert all(e.startswith(REVIEW_DECISIONS_FILE) for e in exc_info.value.errors)


# --- seuils de la zone ambiguë (ajout additif à DedupSettings, E1) ----------------------

BASE = {"max_distance_m": 50, "min_name_similarity": 0.85, "require_same_category": True}


def test_review_thresholds_have_defaults_so_old_files_stay_valid() -> None:
    settings = DedupSettings(**BASE)

    assert (settings.review_name_similarity, settings.review_max_distance_m) == (0.70, 150)


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"review_name_similarity": 0.9}, "review_name_similarity"),
        ({"review_max_distance_m": 30}, "review_max_distance_m"),
        ({"review_name_similarity": 0.4}, "greater than or equal to 0.5"),
    ],
)
def test_review_thresholds_must_widen_the_merge_thresholds(update: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        DedupSettings(**{**BASE, **update})
