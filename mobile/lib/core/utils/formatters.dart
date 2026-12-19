/// Mises en forme des valeurs affichées (durées, coûts, distances).
abstract final class Formatters {
  /// « 45 min », « 1 h », « 2 h 30 ».
  static String duration(int minutes) {
    if (minutes < 60) return '$minutes min';
    final hours = minutes ~/ 60;
    final rest = minutes % 60;
    return rest == 0 ? '$hours h' : '$hours h ${rest.toString().padLeft(2, '0')}';
  }

  /// « Gratuit » ou « 100 MAD ».
  static String cost(int mad) => mad == 0 ? 'Gratuit' : '$mad MAD';

  /// « 850 m » ou « 2,4 km ».
  static String distance(double km) {
    if (km < 1) return '${(km * 1000).round()} m';
    return '${km.toStringAsFixed(1).replaceAll('.', ',')} km';
  }
}
