/// Chemins de navigation de l'application, définis en un seul endroit.
abstract final class AppRoutes {
  static const home = '/';
  static const explore = '/explore';
  static const recommendations = '/recommendations';
  static const itinerary = '/itinerary';
  static const map = '/map';
  static const preferences = '/preferences';

  /// Paramètre de chemin de l'écran de détail d'un lieu.
  static const placeIdParam = 'placeId';

  /// Détail d'un lieu, affiché dans l'onglet Explorer.
  static String placeDetails(String placeId) => '$explore/places/${Uri.encodeComponent(placeId)}';
}
