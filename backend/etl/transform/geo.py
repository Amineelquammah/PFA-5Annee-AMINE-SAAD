"""Coordonnées : validation, distance et recherche des voisins proches.

La distance Haversine (sphère de rayon moyen) suffit à l'échelle de quelques centaines de mètres :
l'écart avec l'ellipsoïde WGS84 est inférieur à 0,5 %. PostGIS n'intervient qu'en E6.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence

from etl.settings import BBox

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_DEGREE_LAT = 111_320.0
COORD_DECIMALS = 7  # environ 1 cm


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    h = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def coordinate_problem(lat: float, lon: float) -> str | None:
    """Raison pour laquelle des coordonnées sont INVALIDES (pas manquantes), ou None."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return "coordonnées non finies"
    if not -90 <= lat <= 90:
        return f"latitude hors limites ({lat})"
    if not -180 <= lon <= 180:
        return f"longitude hors limites ({lon})"
    if lat == 0 and lon == 0:
        return "coordonnées (0, 0)"
    return None


def inside_bbox(lat: float, lon: float, bbox: BBox) -> bool:
    """Bords inclus."""
    return bbox.south <= lat <= bbox.north and bbox.west <= lon <= bbox.east


def pairs_within(
    points: Sequence[tuple[float, float]], max_m: float
) -> list[tuple[int, int, float]]:
    """Paires (i, j, distance) avec i < j et distance <= max_m, triées.

    Index en grille : chaque point n'est comparé qu'aux points des 9 cellules voisines. Les
    cellules mesurent au moins `max_m` dans les deux directions (largeur en longitude calculée à
    la latitude la plus éloignée de l'équateur), donc aucune paire proche n'est oubliée.
    """
    if not points:
        return []
    max_abs_lat = min(89.0, max(abs(lat) for lat, _ in points))
    cell_lat = max_m / METERS_PER_DEGREE_LAT
    cell_lon = max_m / (METERS_PER_DEGREE_LAT * math.cos(math.radians(max_abs_lat)))

    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, (lat, lon) in enumerate(points):
        grid[(math.floor(lat / cell_lat), math.floor(lon / cell_lon))].append(index)

    pairs = []
    for (row, col), members in grid.items():
        neighbours = [
            j for dr in (-1, 0, 1) for dc in (-1, 0, 1) for j in grid.get((row + dr, col + dc), ())
        ]
        for i in members:
            for j in neighbours:
                if i < j:
                    distance = haversine_m(*points[i], *points[j])
                    if distance <= max_m:
                        pairs.append((i, j, distance))
    return sorted(pairs)
