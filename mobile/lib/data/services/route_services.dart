import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../models/place.dart';
import 'geo_distance.dart';

/// Optimisation de l'ordre de visite.
///
/// Point d'extension prévu pour l'algorithme du projet (plus proche voisin
/// puis 2-opt sur une matrice de temps de trajet calculée côté backend,
/// éventuellement via OSRM). Seule une estimation locale existe aujourd'hui :
/// [StraightLineOrderOptimizer].
abstract interface class RouteOptimizer {
  /// Description affichée à l'utilisateur (honnête sur la méthode utilisée).
  String get methodLabel;

  /// Renvoie les mêmes lieux dans l'ordre de visite proposé.
  Future<List<Place>> optimizeOrder(List<Place> stops);
}

/// Estimation locale et provisoire : heuristique du plus proche voisin sur
/// les distances **à vol d'oiseau**, en partant du premier lieu de la liste.
///
/// Elle ne tient compte ni des rues, ni des horaires, ni du 2-opt : ce n'est
/// pas un calcul d'itinéraire routier.
class StraightLineOrderOptimizer implements RouteOptimizer {
  const StraightLineOrderOptimizer();

  @override
  String get methodLabel => 'Estimation locale à vol d’oiseau (plus proche voisin)';

  @override
  Future<List<Place>> optimizeOrder(List<Place> stops) async {
    if (stops.length < 3) return List.of(stops);
    final remaining = List.of(stops.skip(1));
    final ordered = [stops.first];
    while (remaining.isNotEmpty) {
      final last = ordered.last.location;
      remaining.sort(
        (a, b) => straightLineKm(last, a.location).compareTo(straightLineKm(last, b.location)),
      );
      ordered.add(remaining.removeAt(0));
    }
    return ordered;
  }
}

/// Tracé du parcours entre les étapes.
///
/// Aujourd'hui des segments droits ([StraightLineGeometry]) ; plus tard la
/// géométrie réelle des rues fournie par le backend (OSRM).
abstract interface class RouteGeometryProvider {
  /// Vrai si le tracé suit les rues ; faux pour des segments à vol d'oiseau.
  bool get followsStreets;

  /// Points du tracé reliant les étapes, dans l'ordre.
  List<GeoPoint> pathFor(List<Place> stops);

  /// Distance du parcours en kilomètres.
  double distanceKm(List<Place> stops);

  /// Temps de marche estimé du parcours, en minutes.
  int walkingMinutes(List<Place> stops);
}

/// Segments droits entre les étapes.
///
/// La distance réelle à pied est approchée par la distance à vol d'oiseau
/// multipliée par [detourFactor] (rues sinueuses de la médina), parcourue à
/// [walkingSpeedKmh]. Ces deux constantes sont des hypothèses.
class StraightLineGeometry implements RouteGeometryProvider {
  const StraightLineGeometry();

  static const detourFactor = 1.3;
  static const walkingSpeedKmh = 4.5;

  @override
  bool get followsStreets => false;

  @override
  List<GeoPoint> pathFor(List<Place> stops) => [for (final stop in stops) stop.location];

  @override
  double distanceKm(List<Place> stops) {
    var total = 0.0;
    for (var i = 1; i < stops.length; i++) {
      total += straightLineKm(stops[i - 1].location, stops[i].location);
    }
    return total;
  }

  @override
  int walkingMinutes(List<Place> stops) =>
      (distanceKm(stops) * detourFactor / walkingSpeedKmh * 60).round();
}

final routeOptimizerProvider = Provider<RouteOptimizer>(
  (ref) => const StraightLineOrderOptimizer(),
);

final routeGeometryProvider = Provider<RouteGeometryProvider>(
  (ref) => const StraightLineGeometry(),
);
