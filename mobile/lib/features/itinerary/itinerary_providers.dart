import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../data/models/place.dart';
import '../../data/models/sourced_value.dart';
import '../../data/services/itinerary_service.dart';
import '../../data/services/route_services.dart';
import '../places/places_providers.dart';

/// Identifiants des lieux de l'itinéraire, dans l'ordre de visite.
///
/// Conservé en mémoire pendant la session (aucune persistance, aucun compte).
class ItineraryController extends Notifier<List<String>> {
  @override
  List<String> build() => const [];

  bool contains(String placeId) => state.contains(placeId);

  void add(String placeId) {
    if (!state.contains(placeId)) state = [...state, placeId];
  }

  void addAll(Iterable<String> placeIds) {
    final next = [...state];
    for (final id in placeIds) {
      if (!next.contains(id)) next.add(id);
    }
    state = next;
  }

  void remove(String placeId) => state = [
    for (final id in state)
      if (id != placeId) id,
  ];

  /// Ajoute ou retire le lieu ; renvoie vrai s'il est désormais dans l'itinéraire.
  bool toggle(String placeId) {
    if (state.contains(placeId)) {
      remove(placeId);
      return false;
    }
    add(placeId);
    return true;
  }

  /// Déplacement manuel : [newIndex] est la position finale de l'élément
  /// (convention de `ReorderableListView.onReorderItem`).
  void move(int oldIndex, int newIndex) {
    final next = [...state];
    final id = next.removeAt(oldIndex);
    next.insert(newIndex.clamp(0, next.length), id);
    state = next;
  }

  void setOrder(List<String> placeIds) => state = List.unmodifiable(placeIds);

  void clear() => state = const [];
}

final itineraryProvider = NotifierProvider<ItineraryController, List<String>>(
  ItineraryController.new,
);

/// Synthèse estimée de l'itinéraire.
class ItinerarySummary {
  const ItinerarySummary({
    required this.stops,
    required this.path,
    required this.totalCostMad,
    required this.visitMinutes,
    required this.walkingMinutes,
    required this.distanceKm,
    required this.missingCostCount,
    required this.missingDurationCount,
    required this.containsEstimates,
    required this.pathFollowsStreets,
    this.routeLabel,
    this.routeWarnings = const [],
    this.plannedTotalMinutes,
  });

  final List<Place> stops;
  final List<GeoPoint> path;

  /// Somme des coûts connus (estimés ou réels), en dirhams.
  final int totalCostMad;

  /// Somme des durées de visite connues.
  final int visitMinutes;

  /// Temps de marche estimé entre les étapes.
  final int walkingMinutes;
  final double distanceKm;
  final int missingCostCount;
  final int missingDurationCount;

  /// Vrai si au moins une valeur additionnée est une estimation.
  final bool containsEstimates;
  final bool pathFollowsStreets;

  /// Méthode du calcul d'itinéraire (backend) ; `null` pour l'estimation locale.
  final String? routeLabel;
  final List<String> routeWarnings;

  /// Durée totale du backend (`total_duration_min`) quand l'itinéraire est calculé.
  final int? plannedTotalMinutes;

  int get totalMinutes => plannedTotalMinutes ?? visitMinutes + walkingMinutes;
}

/// Lieux de l'itinéraire résolus dans le catalogue, dans l'ordre.
final itineraryStopsProvider = FutureProvider<List<Place>>((ref) async {
  final places = await ref.watch(placesProvider.future);
  final byId = {for (final place in places) place.id: place};
  return [for (final id in ref.watch(itineraryProvider)) ?byId[id]];
}, retry: (retryCount, error) => null);

final itinerarySummaryProvider = FutureProvider<ItinerarySummary>((ref) async {
  final stops = await ref.watch(itineraryStopsProvider.future);
  final geometry = ref.watch(routeGeometryProvider);
  final plan = ref.watch(routePlanProvider);
  final computed = plan != null && plan.matches([for (final stop in stops) stop.id]) ? plan : null;

  var cost = 0;
  var visit = 0;
  var missingCost = 0;
  var missingDuration = 0;
  var estimates = false;
  for (final stop in stops) {
    if (stop.knownCost case final SourcedValue<int> value) {
      cost += value.value;
      estimates |= !value.isFactual;
    } else {
      missingCost++;
    }
    if (stop.visitDuration case final SourcedValue<int> value) {
      visit += value.value;
      estimates |= !value.isFactual;
    } else {
      missingDuration++;
    }
  }

  return ItinerarySummary(
    stops: stops,
    path: computed?.path ?? geometry.pathFor(stops),
    totalCostMad: computed?.costMad ?? cost,
    visitMinutes: computed?.visitMinutes ?? visit,
    walkingMinutes: computed?.walkingMinutes ?? geometry.walkingMinutes(stops),
    distanceKm: computed?.distanceKm ?? geometry.distanceKm(stops),
    missingCostCount: missingCost,
    missingDurationCount: missingDuration,
    containsEstimates: estimates || (computed == null && stops.length > 1),
    pathFollowsStreets: computed?.followsStreets ?? geometry.followsStreets,
    routeLabel: computed?.methodLabel,
    routeWarnings: computed?.warnings ?? const [],
    plannedTotalMinutes: computed?.totalMinutes,
  );
}, retry: (retryCount, error) => null);
