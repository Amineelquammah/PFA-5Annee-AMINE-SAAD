"""Fournisseurs de trajets (ADR 003) : OSRM (profil piéton) et repli Haversine.

Points : (latitude, longitude). Matrices : durées en secondes et distances en mètres.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx

Point = tuple[float, float]


class RoutingError(Exception):
    """Fournisseur injoignable ou réponse inexploitable : l'appelant passe au repli."""


@dataclass(frozen=True)
class Table:
    durations_s: list[list[float]]
    distances_m: list[list[float]]


@dataclass(frozen=True)
class Route:
    geometry: list[Point]
    legs: list[tuple[float, float]]  # (distance_m, duration_s) par tronçon


class RoutingProvider(Protocol):
    name: str

    def table(self, points: Sequence[Point]) -> Table: ...

    def route(self, points: Sequence[Point]) -> Route: ...


def haversine_m(a: Point, b: Point) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


class HaversineProvider:
    """Distance à vol d'oiseau × facteur de détour (rues de la médina), marche à vitesse fixe."""

    name = "haversine"

    def __init__(self, detour_factor: float = 1.3, speed_kmh: float = 4.5) -> None:
        self.detour_factor = detour_factor
        self.speed_ms = speed_kmh / 3.6

    def _leg(self, a: Point, b: Point) -> tuple[float, float]:
        distance = haversine_m(a, b) * self.detour_factor
        return distance, distance / self.speed_ms

    def table(self, points: Sequence[Point]) -> Table:
        legs = [[self._leg(a, b) for b in points] for a in points]
        return Table(
            durations_s=[[d for _, d in row] for row in legs],
            distances_m=[[m for m, _ in row] for row in legs],
        )

    def route(self, points: Sequence[Point]) -> Route:
        legs = [self._leg(a, b) for a, b in zip(points, points[1:], strict=False)]
        return Route(geometry=list(points), legs=legs)


class OsrmProvider:
    """Serveur OSRM (API v1). Par défaut, le serveur public piéton de routing.openstreetmap.de."""

    name = "osrm"

    def __init__(
        self,
        base_url: str,
        profile: str = "foot",
        timeout_s: float = 8.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.profile = profile
        self._client = client or httpx.Client(
            timeout=timeout_s, headers={"User-Agent": "pfa-tourisme-marrakech/1.0"}
        )

    @staticmethod
    def _coordinates(points: Sequence[Point]) -> str:
        return ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)

    def _get(self, service: str, points: Sequence[Point], params: dict[str, str]) -> dict:
        url = f"{self.base_url}/{service}/v1/{self.profile}/{self._coordinates(points)}"
        try:
            response = self._client.get(url, params=params)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise RoutingError(f"OSRM {service} : {error.__class__.__name__}") from error
        if not isinstance(body, dict) or body.get("code") != "Ok":
            code = body.get("code") if isinstance(body, dict) else "?"
            raise RoutingError(f"OSRM {service} : réponse {code}")
        return body

    def table(self, points: Sequence[Point]) -> Table:
        body = self._get("table", points, {"annotations": "duration,distance"})
        durations, distances = body.get("durations"), body.get("distances")
        size = len(points)
        for matrix in (durations, distances):
            if (
                not isinstance(matrix, list)
                or len(matrix) != size
                or any(not isinstance(r, list) or len(r) != size for r in matrix)
                or any(v is None for r in matrix for v in r)
            ):
                raise RoutingError("OSRM table : matrice incomplète (point non routable)")
        return Table(
            durations_s=[[float(v) for v in r] for r in durations],
            distances_m=[[float(v) for v in r] for r in distances],
        )

    def route(self, points: Sequence[Point]) -> Route:
        body = self._get("route", points, {"overview": "full", "geometries": "geojson"})
        try:
            best = body["routes"][0]
            coordinates = best["geometry"]["coordinates"]
            legs = [(float(leg["distance"]), float(leg["duration"])) for leg in best["legs"]]
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise RoutingError("OSRM route : réponse incomplète") from error
        if len(legs) != len(points) - 1:
            raise RoutingError("OSRM route : nombre de tronçons inattendu")
        return Route(geometry=[(lat, lon) for lon, lat in coordinates], legs=legs)
