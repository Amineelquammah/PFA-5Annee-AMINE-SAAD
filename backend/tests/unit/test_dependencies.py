"""Cohérence entre les versions figées (requirements*.txt) et les versions installées.

L'image Docker est construite à partir de ces fichiers et les tests s'y exécutent : si une version
est modifiée sans reconstruire l'image, ce test échoue.
"""

from __future__ import annotations

import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2]
PIN = re.compile(r"^(?P<name>[A-Za-z0-9_.-]+)(?:\[[^\]]+\])?==(?P<version>[^\s;#]+)")


def pinned_requirements() -> list[tuple[str, str, str]]:
    pins = []
    for filename in ("requirements.txt", "requirements-dev.txt"):
        for line in (BACKEND_DIR / filename).read_text(encoding="utf-8").splitlines():
            if match := PIN.match(line.strip()):
                pins.append((filename, match["name"], match["version"]))
    return pins


def test_every_requirement_is_pinned_to_an_exact_version() -> None:
    for filename in ("requirements.txt", "requirements-dev.txt"):
        for line in (BACKEND_DIR / filename).read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith(("#", "-r")):
                assert PIN.match(stripped), f"{filename} : version non figée -> {stripped}"


@pytest.mark.parametrize(
    ("filename", "name", "expected"),
    pinned_requirements(),
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_installed_version_matches_pin(filename: str, name: str, expected: str) -> None:
    try:
        installed = version(name)
    except PackageNotFoundError:
        pytest.fail(f"{name} ({filename}) n'est pas installé : reconstruire l'image Docker")
    assert installed == expected, f"{name} : installé {installed}, figé {expected} ({filename})"


def test_httpx_is_a_runtime_dependency_shared_by_docker_and_tests() -> None:
    runtime = {name.lower() for f, name, _ in pinned_requirements() if f == "requirements.txt"}
    dev = {name.lower() for f, name, _ in pinned_requirements() if f == "requirements-dev.txt"}

    assert "httpx" in runtime
    assert "httpx" not in dev  # une seule source de vérité (héritée via -r requirements.txt)
    assert "respx" in dev
