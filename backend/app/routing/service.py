"""Calcul d'un itinéraire : matrice de temps, ordre NN + 2-opt, tracé et horaires d'arrivée.

OSRM (marche) est utilisé en priorité ; s'il échoue (réseau, quota, point non routable), le calcul
bascule entièrement sur Haversine et un avertissement l'indique. L'itinéraire n'est pas
enregistré (API sans état, ADR 002).
"""

import logging
from datetime import timedelta

from sqlalchemy.orm import Session

from app.routing.optimizer import optimize
from app.routing.providers import (
    HaversineProvider,
    Point,
    Route,
    RoutingError,
    RoutingProvider,
    Table,
)
from app.schemas.itinerary import ItineraryRequest, ItineraryResponse, ItineraryStopOut
from app.services.poi_service import load_pois_by_ids
from app.services.pricing import CostStatus, unpriced_paid_warning

logger = logging.getLogger(__name__)

DEFAULT_VISIT_MIN = 60


class UnknownPlacesError(Exception):
    def __init__(self, missing: list[int]) -> None:
        super().__init__(f"lieux introuvables ou inactifs : {missing}")
        self.missing = missing


def _table(primary: RoutingProvider, fallback: RoutingProvider, points: list[Point], warnings):
    try:
        return primary, primary.table(points)
    except RoutingError as error:
        logger.warning("Matrice OSRM indisponible (%s) : repli Haversine", error)
        warnings.append("Service OSRM indisponible : distances estimées à vol d'oiseau × 1,3")
        return fallback, fallback.table(points)


def _route(provider: RoutingProvider, fallback: RoutingProvider, points: list[Point], warnings):
    if len(points) < 2:
        return provider, Route(geometry=list(points), legs=[])
    try:
        return provider, provider.route(points)
    except RoutingError as error:
        logger.warning("Tracé OSRM indisponible (%s) : repli Haversine", error)
        warnings.append("Tracé OSRM indisponible : segments droits entre les étapes")
        return fallback, fallback.route(points)


def plan_itinerary(
    db: Session,
    request: ItineraryRequest,
    provider: RoutingProvider,
    fallback: RoutingProvider | None = None,
) -> ItineraryResponse:
    fallback = fallback or HaversineProvider()
    places = load_pois_by_ids(db, request.poi_ids)
    found = {p.id for p in places}
    missing = [pid for pid in request.poi_ids if pid not in found]
    if missing:
        raise UnknownPlacesError(missing)

    warnings: list[str] = []
    explicit_start = request.start_latitude is not None
    if explicit_start:
        start: Point = (request.start_latitude, request.start_longitude)  # type: ignore[assignment]
        points = [start] + [(p.latitude, p.longitude) for p in places]
        offset = 1  # indice 0 = départ, indices 1..n = lieux
    else:
        start = (places[0].latitude, places[0].longitude)
        points = [(p.latitude, p.longitude) for p in places]
        offset = 0  # le premier lieu choisi sert de départ

    used, table = _table(provider, fallback, points, warnings)
    result = optimize(table.durations_s, request.return_to_start)
    ordered_points = [points[i] for i in result.order]
    if request.return_to_start:
        ordered_points.append(points[result.order[0]])
    used_route, route = _route(used, fallback, ordered_points, warnings)
    if used_route is not used:
        # Tracé de repli : tronçons cohérents avec la matrice réellement utilisée.
        route = _legs_from_table(table, result.order, request.return_to_start, ordered_points)

    stops: list[ItineraryStopOut] = []
    elapsed_min = 0.0
    total_visit = 0
    leg_index = 0
    for position, point_index in enumerate(result.order):
        place = places[point_index - offset] if point_index >= offset else None
        if place is None:
            continue  # départ explicite : pas une étape
        if position == 0:
            leg_distance, leg_duration = 0.0, 0.0
        else:
            leg_distance, leg_duration = route.legs[leg_index]
            leg_index += 1
        elapsed_min += leg_duration / 60
        visit = int(place.visit_duration_min.value) if place.visit_duration_min else None
        visit = visit or DEFAULT_VISIT_MIN
        arrival = (
            request.start_time + timedelta(minutes=elapsed_min) if request.start_time else None
        )
        departure = arrival + timedelta(minutes=visit) if arrival else None
        stops.append(
            ItineraryStopOut(
                position=len(stops) + 1,
                place=place,
                leg_distance_m=round(leg_distance, 1),
                leg_duration_s=round(leg_duration, 1),
                visit_duration_min=visit,
                arrival_offset_min=round(elapsed_min),
                arrival_time=arrival,
                departure_time=departure,
            )
        )
        elapsed_min += visit
        total_visit += visit

    return_distance = return_duration = None
    if request.return_to_start:
        return_distance, return_duration = route.legs[-1]
        elapsed_min += return_duration / 60
    if any(s.place.visit_duration_min is None for s in stops):
        warnings.append(f"Durée de visite inconnue comptée {DEFAULT_VISIT_MIN} min")
    if any(s.place.hours_status in ("unknown", "osm_unparsed") for s in stops):
        warnings.append("Horaires non confirmés pour certaines étapes : vérifier avant de partir")

    unpriced = sum(s.place.cost_status is CostStatus.PAID_UNKNOWN for s in stops)
    if unpriced:
        warnings.append(unpriced_paid_warning(unpriced))

    total_distance = sum(d for d, _ in route.legs)
    total_travel = sum(t for _, t in route.legs)
    improvement = (
        0.0
        if result.nearest_neighbor_cost == 0
        else 100 * (result.nearest_neighbor_cost - result.cost) / result.nearest_neighbor_cost
    )
    return ItineraryResponse(
        routing_provider=used_route.name,  # type: ignore[arg-type]
        start=start,
        return_to_start=request.return_to_start,
        stops=stops,
        return_leg_distance_m=None if return_distance is None else round(return_distance, 1),
        return_leg_duration_s=None if return_duration is None else round(return_duration, 1),
        total_distance_m=round(total_distance, 1),
        total_travel_s=round(total_travel, 1),
        total_visit_min=total_visit,
        total_duration_min=round(elapsed_min),
        total_cost_mad=sum(s.place.cost_mad.value for s in stops if s.place.cost_mad),
        geometry=route.geometry,
        algorithm={
            "method": "nearest_neighbor+2opt",
            "matrix_provider": used.name,
            "nearest_neighbor_travel_s": round(result.nearest_neighbor_cost, 1),
            "optimized_travel_s": round(result.cost, 1),
            "improvement_pct": round(improvement, 2),
            "two_opt_moves": result.two_opt_moves,
        },
        warnings=warnings,
    )


def _legs_from_table(
    table: Table, order: list[int], return_to_start: bool, geometry: list[Point]
) -> Route:
    sequence = order + ([order[0]] if return_to_start else [])
    legs = [
        (table.distances_m[a][b], table.durations_s[a][b])
        for a, b in zip(sequence, sequence[1:], strict=False)
    ]
    return Route(geometry=geometry, legs=legs)
