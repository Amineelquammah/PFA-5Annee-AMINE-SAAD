import 'sourced_value.dart';

/// Catégories de lieux proposées dans l'application.
enum PlaceCategory {
  monument('Monuments', 'Monument'),
  museum('Musées', 'Musée'),
  garden('Jardins', 'Jardin'),
  souk('Souks', 'Souk'),
  restaurant('Restaurants', 'Restaurant'),
  cafe('Cafés', 'Café');

  const PlaceCategory(this.pluralLabel, this.label);

  /// Libellé d'un filtre ou d'une section (« Musées »).
  final String pluralLabel;

  /// Libellé d'un lieu (« Musée »).
  final String label;
}

/// Coordonnées géographiques (WGS 84), indépendantes de toute bibliothèque de carte.
class GeoPoint {
  const GeoPoint(this.latitude, this.longitude);

  final double latitude;
  final double longitude;

  @override
  bool operator ==(Object other) =>
      other is GeoPoint && other.latitude == latitude && other.longitude == longitude;

  @override
  int get hashCode => Object.hash(latitude, longitude);

  @override
  String toString() => 'GeoPoint($latitude, $longitude)';
}

/// Lieu touristique du catalogue.
///
/// Les champs facultatifs valent `null` quand l'information manque : l'interface
/// l'indique explicitement au lieu d'inventer une valeur.
class Place {
  const Place({
    required this.id,
    required this.name,
    required this.category,
    required this.location,
    this.description,
    this.address,
    this.cost,
    this.visitDuration,
    this.openingHours,
    this.isPopular = false,
  });

  /// Identifiant stable du catalogue local.
  final String id;
  final String name;
  final PlaceCategory category;
  final GeoPoint location;
  final String? description;
  final String? address;

  /// Coût d'entrée ou budget moyen par personne, en dirhams (MAD).
  final SourcedValue<int>? cost;

  /// Durée de visite, en minutes. Toujours estimée (aucun tag OSM ne la fournit).
  final SourcedValue<int>? visitDuration;
  final OpeningHoursInfo? openingHours;

  /// Lieu mis en avant sur l'accueil (notoriété, pas une note d'utilisateurs).
  final bool isPopular;
}
