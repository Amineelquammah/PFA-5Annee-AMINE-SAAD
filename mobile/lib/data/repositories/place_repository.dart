import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_client.dart';
import '../api/api_exception.dart';
import '../local/marrakech_places.dart';
import '../models/place.dart';
import '../models/place_json.dart';

/// Accès au catalogue des lieux.
///
/// L'application utilise [ApiPlaceRepository] (backend FastAPI). [LocalPlaceRepository] reste
/// disponible pour les tests et les démonstrations hors ligne.
abstract interface class PlaceRepository {
  /// Tous les lieux actifs du catalogue.
  Future<List<Place>> fetchPlaces();

  /// Détail d'un lieu ; `null` s'il n'existe pas (ou plus).
  Future<Place?> fetchPlace(String id);
}

/// Catalogue réel : `GET /api/v1/pois` et `GET /api/v1/pois/{id}`.
class ApiPlaceRepository implements PlaceRepository {
  const ApiPlaceRepository(this._api);

  final ApiClient _api;

  /// Limite maximale acceptée par le backend (`limit <= 200`) : le catalogue en compte 170.
  static const pageSize = 200;

  @override
  Future<List<Place>> fetchPlaces() async {
    final places = <Place>[];
    var offset = 0;
    while (true) {
      final response = await _api.getJson(
        '/api/v1/pois',
        query: {'limit': pageSize, 'offset': offset},
      );
      final items = response.body['items'];
      final total = response.body['total'];
      if (items is! List || total is! int) {
        throw const InvalidResponseException('Page de lieux mal formée');
      }
      places.addAll(items.cast<Map<String, dynamic>>().map(PlaceJson.fromJson));
      offset += items.length;
      if (items.isEmpty || offset >= total) return List.unmodifiable(places);
    }
  }

  @override
  Future<Place?> fetchPlace(String id) async {
    if (int.tryParse(id) == null) return null;
    final response = await _api.getJson('/api/v1/pois/$id', acceptedStatusCodes: const {200, 404});
    return response.statusCode == 404 ? null : PlaceJson.fromJson(response.body);
  }
}

/// Catalogue de démonstration embarqué dans l'application (tests, hors ligne).
class LocalPlaceRepository implements PlaceRepository {
  const LocalPlaceRepository([this._places = marrakechPlaces]);

  final List<Place> _places;

  @override
  Future<List<Place>> fetchPlaces() async => List.unmodifiable(_places);

  @override
  Future<Place?> fetchPlace(String id) async {
    for (final place in _places) {
      if (place.id == id) return place;
    }
    return null;
  }
}

final placeRepositoryProvider = Provider<PlaceRepository>(
  (ref) => ApiPlaceRepository(ref.watch(apiClientProvider)),
);
