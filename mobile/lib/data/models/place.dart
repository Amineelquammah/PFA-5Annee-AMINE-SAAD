import 'sourced_value.dart';

/// Catégories de lieux, alignées sur les 9 catégories du backend (`categories.code`).
enum PlaceCategory {
  monument('monument', 'Monuments', 'Monument'),
  museum('museum', 'Musées', 'Musée'),
  garden('garden_park', 'Jardins', 'Jardin'),
  souk('souk_craft', 'Souks', 'Souk'),
  restaurant('restaurant', 'Restaurants', 'Restaurant'),
  cafe('cafe', 'Cafés', 'Café'),
  hammam('hammam_spa', 'Hammams', 'Hammam'),
  viewpoint('square_viewpoint', 'Places et vues', 'Place ou point de vue'),
  religious('religious_site', 'Sites religieux', 'Site religieux');

  const PlaceCategory(this.code, this.pluralLabel, this.label);

  /// Code de la catégorie côté backend (ex. `garden_park`).
  final String code;

  /// Libellé d'un filtre ou d'une section (« Musées »).
  final String pluralLabel;

  /// Libellé d'un lieu (« Musée »).
  final String label;

  /// Catégorie correspondant à un code du backend ; `null` si inconnue.
  static PlaceCategory? fromCode(String code) {
    for (final category in values) {
      if (category.code == code) return category;
    }
    return null;
  }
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
    this.costStatus,
    this.visitDuration,
    this.openingHours,
    this.isPopular = false,
    this.rank,
    this.website,
    this.phone,
    this.cuisine,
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

  /// Statut tarifaire du backend ; `null` pour le catalogue local (voir [price]).
  final CostStatus? costStatus;

  /// Statut affiché. Sans statut du backend, il est déduit de [cost] : une
  /// estimation à 0 MAD n'est jamais une gratuité confirmée.
  CostStatus get price {
    if (costStatus case final status?) return status;
    final cost = this.cost;
    if (cost == null || (!cost.isFactual && cost.value == 0)) return CostStatus.unknown;
    if (!cost.isFactual) return CostStatus.estimated;
    return cost.value == 0 ? CostStatus.free : CostStatus.paid;
  }

  /// Montant additionnable (gratuit, réel ou estimé) ; `null` si le tarif est inconnu.
  SourcedValue<int>? get knownCost => switch (price) {
    CostStatus.free || CostStatus.paid || CostStatus.estimated => cost,
    CostStatus.paidUnknown || CostStatus.unknown => null,
  };

  /// Durée de visite, en minutes. Toujours estimée (aucun tag OSM ne la fournit).
  final SourcedValue<int>? visitDuration;
  final OpeningHoursInfo? openingHours;

  /// Lieu mis en avant sur l'accueil (notoriété, pas une note d'utilisateurs).
  final bool isPopular;

  /// Rang de sélection du catalogue (1 = meilleur score de sélection).
  final int? rank;
  final String? website;
  final String? phone;

  /// Cuisine OSM (`moroccan`, `italian`…), pour les restaurants et cafés.
  final String? cuisine;
}
