import 'dart:math' as math;

import '../models/place.dart';

/// Distance à vol d'oiseau entre deux points, en kilomètres (formule de haversine).
double straightLineKm(GeoPoint a, GeoPoint b) {
  const earthRadiusKm = 6371.0;
  double rad(double degrees) => degrees * math.pi / 180;
  final dLat = rad(b.latitude - a.latitude);
  final dLon = rad(b.longitude - a.longitude);
  final h =
      math.pow(math.sin(dLat / 2), 2) +
      math.cos(rad(a.latitude)) * math.cos(rad(b.latitude)) * math.pow(math.sin(dLon / 2), 2);
  return 2 * earthRadiusKm * math.asin(math.sqrt(h));
}

/// Centre de Marrakech (place Jemaa el-Fna), utilisé pour cadrer les cartes.
const marrakechCenter = GeoPoint(31.6258, -7.9891);
