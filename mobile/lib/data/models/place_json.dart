import '../api/api_exception.dart';
import 'place.dart';
import 'sourced_value.dart';

/// Conversion des réponses du backend (`PoiSummary`, `PoiDetail`, schémas Pydantic de
/// `backend/app/schemas/poi.py`) en [Place].
///
/// Un champ obligatoire absent ou mal typé lève [InvalidResponseException] ; un champ facultatif
/// `null` reste `null` (information manquante, jamais inventée).
abstract final class PlaceJson {
  /// Seuil de `notoriety` (osm_notoriety_proxy) à partir duquel un lieu est mis en avant.
  static const popularThreshold = 0.5;

  static Place fromJson(Map<String, dynamic> json) {
    try {
      final category = json['category'] as Map<String, dynamic>;
      final code = category['code'] as String;
      final notoriety = (json['notoriety'] as num?)?.toDouble();
      return Place(
        id: (json['id'] as int).toString(),
        name: json['name'] as String,
        category: PlaceCategory.fromCode(code) ?? PlaceCategory.monument,
        location: GeoPoint(
          (json['latitude'] as num).toDouble(),
          (json['longitude'] as num).toDouble(),
        ),
        description: json['description'] as String?,
        address: formatAddress(json['address'] as Map<String, dynamic>?),
        cost: _sourced(json['cost_mad'] as Map<String, dynamic>?),
        costStatus: CostStatus.fromCode(json['cost_status'] as String?),
        visitDuration: _sourced(json['visit_duration_min'] as Map<String, dynamic>?),
        openingHours: hoursFromJson(json['opening_hours'] as Map<String, dynamic>?),
        isPopular: notoriety != null && notoriety >= popularThreshold,
        rank: json['rank'] as int?,
        website: json['website'] as String?,
        phone: json['phone'] as String?,
        cuisine: json['cuisine'] as String?,
      );
    } on TypeError catch (error) {
      throw InvalidResponseException('Lieu mal formé : $error');
    }
  }

  static ValueOrigin? _origin(String? value) => switch (value) {
    'osm' => ValueOrigin.osm,
    'estimated' => ValueOrigin.estimated,
    'assumed' => ValueOrigin.assumed,
    'manual' => ValueOrigin.manual,
    _ => null,
  };

  static SourcedValue<int>? _sourced(Map<String, dynamic>? json) {
    if (json == null) return null;
    return SourcedValue(
      (json['value'] as num).round(),
      _origin(json['origin'] as String?) ?? ValueOrigin.estimated,
      basis: json['basis'] as String?,
    );
  }

  /// « 5 Derb Hammam, 40000 Marrakech » à partir des éléments présents ; `null` si rien d'utile.
  static String? formatAddress(Map<String, dynamic>? address) {
    if (address == null) return null;
    final street = [address['housenumber'], address['street']].whereType<String>().join(' ');
    final locality = [address['postcode'], address['city']].whereType<String>().join(' ');
    final parts = [if (street.isNotEmpty) street, if (locality.isNotEmpty) locality];
    return parts.isEmpty ? null : parts.join(', ');
  }

  static const _days = ['mo', 'tu', 'we', 'th', 'fr', 'sa', 'su'];
  static const _dayLabels = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim'];

  /// Horaires hebdomadaires en lignes lisibles (« Lun – Ven : 9 h – 17 h »).
  static OpeningHoursInfo? hoursFromJson(Map<String, dynamic>? json) {
    if (json == null) return null;
    final origin = _origin(json['origin'] as String?) ?? ValueOrigin.assumed;
    final basis = json['basis'] as String?;
    if (json['is_24_7'] == true) {
      return OpeningHoursInfo(lines: const ['Ouvert 24 h/24, 7 j/7'], origin: origin, basis: basis);
    }
    final weekly = json['weekly'] as Map<String, dynamic>?;
    final lines = weekly == null ? <String>[] : _weeklyLines(weekly);
    if (lines.isEmpty) {
      final raw = json['raw'] as String?;
      if (raw == null) return null;
      lines.add(raw);
    }
    return OpeningHoursInfo(lines: lines, origin: origin, basis: basis);
  }

  static List<String> _weeklyLines(Map<String, dynamic> weekly) {
    final perDay = [
      for (final day in _days) _rangesText(weekly[day] as List<dynamic>? ?? const []),
    ];
    final lines = <String>[];
    var start = 0;
    for (var i = 1; i <= _days.length; i++) {
      if (i == _days.length || perDay[i] != perDay[start]) {
        final label = i - 1 == start
            ? _dayLabels[start]
            : '${_dayLabels[start]} – ${_dayLabels[i - 1]}';
        lines.add('$label : ${perDay[start]}');
        start = i;
      }
    }
    return lines;
  }

  static String _rangesText(List<dynamic> ranges) {
    final open = [
      for (final range in ranges.cast<Map<String, dynamic>>())
        if (range['state'] == 'open')
          '${_time(range['start'] as String)} – ${_time(range['end'] as String)}'
        else if (range['state'] == 'unknown')
          '${_time(range['start'] as String)} – ${_time(range['end'] as String)} (à confirmer)',
    ];
    return open.isEmpty ? 'fermé' : open.join(', ');
  }

  /// « 09:00 » → « 9 h », « 17:30 » → « 17 h 30 ».
  static String _time(String value) {
    final parts = value.split(':');
    final hours = int.tryParse(parts.first) ?? 0;
    final minutes = parts.length > 1 ? parts[1] : '00';
    return minutes == '00' ? '$hours h' : '$hours h $minutes';
  }
}
