"""Outils partagés par les tests de la collecte (aucun accès réseau)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from etl.extract.overpass_client import OverpassResponse

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "overpass"
TEST_ENDPOINT = "https://overpass.test/api/interpreter"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES_DIR / name).read_bytes()


def make_payload(elements: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "version": 0.6,
        "generator": "test",
        "osm3s": {"timestamp_osm_base": "2026-12-06T08:59:21Z", "copyright": "ODbL"},
        "elements": elements if elements is not None else [],
    }


def make_response(
    elements: list[dict[str, Any]] | None = None, endpoint: str = TEST_ENDPOINT
) -> OverpassResponse:
    payload = make_payload(elements)
    return OverpassResponse(endpoint, json.dumps(payload).encode("utf-8"), payload)


def node(osm_id: int, **tags: str) -> dict[str, Any]:
    return {"type": "node", "id": osm_id, "lat": 31.63, "lon": -7.99, "tags": tags}


class FakeClient:
    """Faux client Overpass : `behaviour(numéro_d_appel, requête)` renvoie une réponse ou lève."""

    def __init__(self, behaviour: Callable[[int, str], OverpassResponse]) -> None:
        self._behaviour = behaviour
        self.queries: list[str] = []

    def fetch(self, query: str) -> OverpassResponse:
        self.queries.append(query)
        return self._behaviour(len(self.queries), query)
