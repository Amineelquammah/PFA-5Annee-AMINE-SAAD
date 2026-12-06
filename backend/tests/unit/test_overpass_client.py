"""Client Overpass : nouvelles tentatives, serveur de secours, refus des réponses incomplètes.

Les réponses HTTP sont simulées avec respx : aucun accès réseau.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import httpx
import pytest
import respx

from etl.extract.overpass_client import (
    InvalidOverpassResponse,
    OverpassClient,
    OverpassQueryError,
    OverpassUnavailableError,
    validate_payload,
)
from etl.settings import OverpassSettings
from tests.unit.extract_helpers import fixture_bytes, make_payload

PRIMARY = "https://primary.test/api/interpreter"
FALLBACK = "https://fallback.test/api/interpreter"
JSON = {"content-type": "application/json"}


@pytest.fixture
def settings() -> OverpassSettings:
    return OverpassSettings(
        endpoints=(PRIMARY, FALLBACK),
        user_agent="pfa-tourisme-tests/1.0",
        query_timeout_s=90,
        max_retries=2,
        backoff_initial_s=5,
        backoff_max_s=12,
        pause_between_queries_s=0,
    )


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def client(settings: OverpassSettings, sleeps: list[float]) -> Iterator[OverpassClient]:
    with httpx.Client() as http:
        yield OverpassClient(settings, http, sleep=sleeps.append)


def ok(body: bytes | None = None) -> httpx.Response:
    return httpx.Response(200, content=body or fixture_bytes("museum_ok.json"), headers=JSON)


# ---------------------------------------------------------------------------
# Succès et conservation intégrale
# ---------------------------------------------------------------------------


@respx.mock
def test_success_returns_exact_bytes_and_full_metadata(
    client: OverpassClient, sleeps: list[float]
) -> None:
    raw = fixture_bytes("museum_ok.json")
    route = respx.post(PRIMARY).mock(return_value=ok(raw))

    response = client.fetch("[out:json];node;out;")

    assert response.body == raw  # octets exacts, aucune réécriture
    assert response.endpoint == PRIMARY
    assert response.element_count == 4
    assert response.osm_base_timestamp == "2026-12-06T08:59:21Z"
    assert response.data["osm3s"]["copyright"].endswith("ODbL.")
    assert response.data["elements"][0]["tags"]["name:ar"] == "متحف مراكش"
    assert sleeps == []
    assert route.call_count == 1


@respx.mock
def test_query_and_user_agent_are_sent(client: OverpassClient) -> None:
    route = respx.post(PRIMARY).mock(return_value=ok())

    client.fetch("[out:json];node;out;")

    request = route.calls.last.request
    assert request.headers["user-agent"] == "pfa-tourisme-tests/1.0"
    assert b"data=" in request.content


# ---------------------------------------------------------------------------
# Nouvelles tentatives
# ---------------------------------------------------------------------------


@respx.mock
def test_retries_with_exponential_backoff_then_succeeds(
    client: OverpassClient, sleeps: list[float]
) -> None:
    respx.post(PRIMARY).mock(side_effect=[httpx.Response(429), httpx.Response(504), ok()])

    response = client.fetch("q")

    assert response.endpoint == PRIMARY
    assert sleeps == [5, 10]


@respx.mock
def test_backoff_is_capped(settings: OverpassSettings, sleeps: list[float]) -> None:
    capped = settings.model_copy(update={"max_retries": 4})
    respx.post(PRIMARY).mock(side_effect=[httpx.Response(503)] * 4 + [ok()])

    with httpx.Client() as http:
        OverpassClient(capped, http, sleep=sleeps.append).fetch("q")

    assert sleeps == [5, 10, 12, 12]  # plafonné à backoff_max_s = 12


@respx.mock
def test_retry_after_header_is_respected(client: OverpassClient, sleeps: list[float]) -> None:
    respx.post(PRIMARY).mock(side_effect=[httpx.Response(429, headers={"retry-after": "30"}), ok()])

    client.fetch("q")

    assert sleeps == [30]  # plus long que le délai calculé (5 s) : on respecte le serveur


@respx.mock
def test_timeouts_and_network_errors_are_retried(
    client: OverpassClient, sleeps: list[float]
) -> None:
    respx.post(PRIMARY).mock(
        side_effect=[httpx.ReadTimeout("lent"), httpx.ConnectError("coupé"), ok()]
    )

    assert client.fetch("q").element_count == 4
    assert len(sleeps) == 2


# ---------------------------------------------------------------------------
# Serveur de secours
# ---------------------------------------------------------------------------


@respx.mock
def test_switches_to_fallback_after_exhausting_retries_on_primary(
    client: OverpassClient, sleeps: list[float]
) -> None:
    at_capacity = httpx.Response(
        502, content=fixture_bytes("at_capacity_502.txt"), headers={"content-type": "text/plain"}
    )
    primary = respx.post(PRIMARY).mock(return_value=at_capacity)
    fallback = respx.post(FALLBACK).mock(return_value=ok())

    response = client.fetch("q")

    assert response.endpoint == FALLBACK
    assert primary.call_count == 3  # 1 + max_retries
    assert fallback.call_count == 1
    assert sleeps == [5, 10]  # pas d'attente inutile avant de changer de serveur


@respx.mock
def test_non_retryable_status_switches_server_immediately(client: OverpassClient) -> None:
    primary = respx.post(PRIMARY).mock(return_value=httpx.Response(406))
    respx.post(FALLBACK).mock(return_value=ok())

    assert client.fetch("q").endpoint == FALLBACK
    assert primary.call_count == 1


@respx.mock
def test_all_servers_failing_raises_detailed_error(client: OverpassClient) -> None:
    respx.post(PRIMARY).mock(return_value=httpx.Response(504))
    respx.post(FALLBACK).mock(return_value=httpx.Response(503))

    with pytest.raises(OverpassUnavailableError) as exc_info:
        client.fetch("q")

    attempts = exc_info.value.attempts
    assert len(attempts) == 6
    assert {a.endpoint for a in attempts} == {PRIMARY, FALLBACK}
    assert "HTTP 503" in str(exc_info.value)


@respx.mock
def test_bad_request_stops_immediately_without_retry_or_fallback(
    client: OverpassClient, sleeps: list[float]
) -> None:
    primary = respx.post(PRIMARY).mock(return_value=httpx.Response(400, text="parse error"))
    fallback = respx.post(FALLBACK).mock(return_value=ok())

    with pytest.raises(OverpassQueryError, match="HTTP 400"):
        client.fetch("requête invalide")

    assert primary.call_count == 1
    assert fallback.call_count == 0
    assert sleeps == []


# ---------------------------------------------------------------------------
# Réponses 200 refusées (jamais renvoyées, donc jamais sauvegardées)
# ---------------------------------------------------------------------------


@respx.mock
@pytest.mark.parametrize(
    "bad_response",
    [
        pytest.param(
            httpx.Response(200, content=fixture_bytes("partial_remark.json"), headers=JSON),
            id="remark-réponse-partielle",
        ),
        pytest.param(httpx.Response(200, content=b'{"elem', headers=JSON), id="json-tronqué"),
        pytest.param(
            httpx.Response(
                200, content=b"<html>erreur</html>", headers={"content-type": "text/html"}
            ),
            id="html",
        ),
    ],
)
def test_invalid_200_response_is_retried_never_returned(
    client: OverpassClient, bad_response: httpx.Response
) -> None:
    primary = respx.post(PRIMARY).mock(side_effect=[bad_response, ok()])

    response = client.fetch("q")

    assert primary.call_count == 2
    assert "remark" not in response.data


def _without(key: str) -> dict:
    return {k: v for k, v in make_payload().items() if k != key}


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        pytest.param(
            {**make_payload(), "remark": "runtime error: out of memory"}, "remark", id="remark"
        ),
        pytest.param(_without("elements"), "elements", id="sans-elements"),
        pytest.param({**make_payload(), "elements": {}}, "elements", id="elements-non-liste"),
        pytest.param(_without("osm3s"), "osm3s", id="sans-osm3s"),
        pytest.param({**make_payload(), "osm3s": {}}, "osm3s", id="sans-timestamp"),
        pytest.param([1, 2], "objet attendu", id="pas-un-objet"),
    ],
)
def test_validate_payload_rejects_incomplete_results(payload: object, message: str) -> None:
    with pytest.raises(InvalidOverpassResponse, match=message):
        validate_payload(json.dumps(payload).encode(), "application/json")


def test_validate_payload_accepts_complete_result() -> None:
    data = validate_payload(fixture_bytes("museum_ok.json"), "application/json; charset=utf-8")

    assert len(data["elements"]) == 4
