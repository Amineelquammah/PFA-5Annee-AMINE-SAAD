import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_client.dart';
import '../api/api_exception.dart';
import '../models/place.dart';
import 'route_services.dart';

/// Itinéraire calculé : ordre de visite, tracé et totaux.
class ItineraryPlan {
  const ItineraryPlan({
    required this.placeIds,
    required this.path,
    required this.distanceKm,
    required this.walkingMinutes,
    required this.followsStreets,
    required this.methodLabel,
    this.warnings = const [],
    this.improvementPct,
    this.visitMinutes,
    this.totalMinutes,
    this.costMad,
  });

  /// Identifiants des lieux dans l'ordre de visite optimisé ; le premier est le point de départ
  /// (le backend garde le premier lieu de la liste envoyée comme départ fixe).
  final List<String> placeIds;
  final List<GeoPoint> path;
  final double distanceKm;
  final int walkingMinutes;

  /// Vrai si le tracé suit les rues (OSRM) ; faux pour des segments à vol d'oiseau.
  final bool followsStreets;
  final String methodLabel;
  final List<String> warnings;

  /// Gain de 2-opt par rapport au plus proche voisin seul (en %).
  final double? improvementPct;

  /// Totaux du backend (`total_visit_min`, `total_duration_min`, `total_cost_mad`) ; `null` pour
  /// l'estimation locale. Une durée de visite inconnue y est comptée par défaut (voir warnings).
  final int? visitMinutes;
  final int? totalMinutes;
  final int? costMad;

  /// Vrai si le plan correspond exactement à ces étapes, dans cet ordre.
  bool matches(List<String> ids) => listEquals(placeIds, ids);
}

/// Calcul d'un itinéraire optimisé pour des lieux choisis.
abstract interface class ItineraryService {
  Future<ItineraryPlan> plan(List<Place> stops);
}

/// `POST /api/v1/itineraries` (schémas `backend/app/schemas/itinerary.py`) : ordre par plus
/// proche voisin + 2-opt, trajets à pied OSRM (repli Haversine côté serveur).
class ApiItineraryService implements ItineraryService {
  const ApiItineraryService(this._api);

  final ApiClient _api;

  static const timeout = Duration(seconds: 20);

  /// Nombre maximal d'étapes accepté par le backend.
  static const maxStops = 12;

  @override
  Future<ItineraryPlan> plan(List<Place> stops) async {
    final ids = [for (final place in stops) int.parse(place.id)];
    final response = await _api.postJson('/api/v1/itineraries', {'poi_ids': ids}, timeout: timeout);
    return parse(response.body);
  }

  static ItineraryPlan parse(Map<String, dynamic> body) {
    try {
      final provider = body['routing_provider'] as String;
      final algorithm = body['algorithm'] as Map<String, dynamic>;
      final stops = (body['stops'] as List<dynamic>).cast<Map<String, dynamic>>();
      return ItineraryPlan(
        placeIds: [
          for (final stop in stops)
            ((stop['place'] as Map<String, dynamic>)['id'] as int).toString(),
        ],
        path: [
          for (final point in (body['geometry'] as List<dynamic>).cast<List<dynamic>>())
            GeoPoint((point[0] as num).toDouble(), (point[1] as num).toDouble()),
        ],
        distanceKm: (body['total_distance_m'] as num).toDouble() / 1000,
        walkingMinutes: ((body['total_travel_s'] as num).toDouble() / 60).round(),
        followsStreets: provider == 'osrm',
        methodLabel: provider == 'osrm'
            ? 'Trajets à pied OSRM · plus proche voisin + 2-opt'
            : 'Estimation à vol d’oiseau × 1,3 (OSRM indisponible) · plus proche voisin + 2-opt',
        warnings: (body['warnings'] as List<dynamic>).cast<String>(),
        improvementPct: (algorithm['improvement_pct'] as num?)?.toDouble(),
        visitMinutes: (body['total_visit_min'] as num?)?.round(),
        totalMinutes: (body['total_duration_min'] as num?)?.round(),
        costMad: (body['total_cost_mad'] as num?)?.round(),
      );
    } on TypeError catch (error) {
      throw InvalidResponseException('Itinéraire mal formé : $error');
    }
  }
}

/// Estimation locale (tests, hors ligne) : plus proche voisin à vol d'oiseau.
class LocalItineraryService implements ItineraryService {
  const LocalItineraryService({
    this.optimizer = const StraightLineOrderOptimizer(),
    this.geometry = const StraightLineGeometry(),
  });

  final RouteOptimizer optimizer;
  final RouteGeometryProvider geometry;

  @override
  Future<ItineraryPlan> plan(List<Place> stops) async {
    final ordered = await optimizer.optimizeOrder(stops);
    return ItineraryPlan(
      placeIds: [for (final place in ordered) place.id],
      path: geometry.pathFor(ordered),
      distanceKm: geometry.distanceKm(ordered),
      walkingMinutes: geometry.walkingMinutes(ordered),
      followsStreets: geometry.followsStreets,
      methodLabel: optimizer.methodLabel,
    );
  }
}

final itineraryServiceProvider = Provider<ItineraryService>(
  (ref) => ApiItineraryService(ref.watch(apiClientProvider)),
);

/// Dernier itinéraire calculé ; utilisé tant que les étapes et leur ordre n'ont pas changé.
class RoutePlanController extends Notifier<ItineraryPlan?> {
  @override
  ItineraryPlan? build() => null;

  void set(ItineraryPlan plan) => state = plan;

  void clear() => state = null;
}

final routePlanProvider = NotifierProvider<RoutePlanController, ItineraryPlan?>(
  RoutePlanController.new,
);
