"""Optimisation NN + 2-opt et fournisseurs de trajets (sans réseau : OSRM simulé par respx)."""

import httpx
import pytest
import respx

from app.routing.optimizer import nearest_neighbor, optimize, path_cost, two_opt
from app.routing.providers import HaversineProvider, OsrmProvider, RoutingError, haversine_m

JEMAA = (31.62583, -7.98917)
KOUTOUBIA = (31.62361, -7.99361)
OSRM = "https://osrm.test/routed-foot"


def euclid(points: list[tuple[float, float]]) -> list[list[float]]:
    return [[((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for b in points] for a in points]


def test_nearest_neighbor_starts_at_zero_and_visits_all() -> None:
    matrix = euclid([(0, 0), (5, 0), (1, 0), (3, 0)])
    assert nearest_neighbor(matrix) == [0, 2, 3, 1]


def test_two_opt_removes_a_crossing() -> None:
    # Carré : l'ordre 0-2-1-3 se croise, 0-1-2-3 (ou 0-3-2-1) est optimal.
    matrix = euclid([(0, 0), (0, 1), (1, 1), (1, 0)])
    crossed = [0, 2, 1, 3]
    improved, moves = two_opt(crossed, matrix, return_to_start=True)
    assert improved[0] == 0
    assert moves >= 1
    assert path_cost(improved, matrix, True) == pytest.approx(4.0)
    assert path_cost(improved, matrix, True) < path_cost(crossed, matrix, True)


def test_optimize_never_worse_than_nearest_neighbor() -> None:
    points = [(0, 0), (2, 3), (5, 1), (1, 4), (6, 5), (3, 0), (4, 4), (0, 6)]
    matrix = euclid(points)
    for closed in (False, True):
        result = optimize(matrix, closed)
        assert sorted(result.order) == list(range(len(points)))
        assert result.order[0] == 0
        assert result.cost <= result.nearest_neighbor_cost + 1e-9


def test_asymmetric_matrix_is_supported() -> None:
    matrix = [[0, 1, 10], [10, 0, 1], [1, 10, 0]]
    result = optimize(matrix, return_to_start=True)
    assert result.order == [0, 1, 2]
    assert result.cost == 3


def test_optimize_handles_tiny_inputs() -> None:
    assert optimize([]).order == []
    assert optimize([[0]]).order == [0]


def test_haversine_distance_and_walking_time() -> None:
    distance = haversine_m(JEMAA, KOUTOUBIA)
    assert 450 < distance < 500
    table = HaversineProvider(detour_factor=1.3, speed_kmh=4.5).table([JEMAA, KOUTOUBIA])
    assert table.distances_m[0][1] == pytest.approx(distance * 1.3)
    assert table.durations_s[0][1] == pytest.approx(distance * 1.3 / (4.5 / 3.6))
    assert table.durations_s[0][0] == 0


@respx.mock
def test_osrm_table_and_route_are_parsed() -> None:
    respx.get(url__startswith=f"{OSRM}/table/v1/foot/").respond(
        json={
            "code": "Ok",
            "durations": [[0, 400], [410, 0]],
            "distances": [[0, 520], [530, 0]],
        }
    )
    respx.get(url__startswith=f"{OSRM}/route/v1/foot/").respond(
        json={
            "code": "Ok",
            "routes": [
                {
                    "geometry": {"coordinates": [[-7.98917, 31.62583], [-7.99361, 31.62361]]},
                    "legs": [{"distance": 523.0, "duration": 418.6}],
                }
            ],
        }
    )
    provider = OsrmProvider(OSRM)
    table = provider.table([JEMAA, KOUTOUBIA])
    assert table.durations_s == [[0, 400], [410, 0]]
    route = provider.route([JEMAA, KOUTOUBIA])
    assert route.geometry == [JEMAA, KOUTOUBIA]
    assert route.legs == [(523.0, 418.6)]
    called = respx.calls[0].request.url
    assert "-7.989170,31.625830;-7.993610,31.623610" in str(called)


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503),
        httpx.Response(200, json={"code": "NoRoute"}),
        httpx.Response(200, text="pas du json"),
        httpx.Response(
            200,
            json={"code": "Ok", "durations": [[0, None], [1, 0]], "distances": [[0, 1], [1, 0]]},
        ),
    ],
)
def test_osrm_errors_raise_routing_error(response: httpx.Response) -> None:
    respx.get(url__startswith=f"{OSRM}/table/").mock(return_value=response)
    with pytest.raises(RoutingError):
        OsrmProvider(OSRM).table([JEMAA, KOUTOUBIA])


@respx.mock
def test_osrm_timeout_raises_routing_error() -> None:
    respx.get(url__startswith=f"{OSRM}/route/").mock(side_effect=httpx.ConnectTimeout("lent"))
    with pytest.raises(RoutingError):
        OsrmProvider(OSRM).route([JEMAA, KOUTOUBIA])
