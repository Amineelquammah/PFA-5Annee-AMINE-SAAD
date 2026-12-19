import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../local/marrakech_places.dart';
import '../models/place.dart';

/// Accès au catalogue des lieux.
///
/// L'interface reste indépendante de la source : aujourd'hui un catalogue
/// local ([LocalPlaceRepository]), demain un dépôt fondé sur `ApiClient` quand
/// le backend exposera le catalogue (aucun endpoint n'existe encore).
abstract interface class PlaceRepository {
  /// Tous les lieux du catalogue.
  Future<List<Place>> fetchPlaces();
}

/// Catalogue de démonstration embarqué dans l'application.
class LocalPlaceRepository implements PlaceRepository {
  const LocalPlaceRepository([this._places = marrakechPlaces]);

  final List<Place> _places;

  @override
  Future<List<Place>> fetchPlaces() async => List.unmodifiable(_places);
}

final placeRepositoryProvider = Provider<PlaceRepository>((ref) => const LocalPlaceRepository());
