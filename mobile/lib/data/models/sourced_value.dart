/// Origine d'une valeur du catalogue, alignée sur le backend (ADR 006, D6).
enum ValueOrigin {
  /// Lue dans un tag OpenStreetMap.
  osm,

  /// Valeur par défaut de la catégorie (coût, durée) : jamais un prix officiel.
  estimated,

  /// Hypothèse de repli (horaires) : jamais un horaire confirmé.
  assumed,

  /// Ajout humain vérifié.
  manual,
}

/// Statut tarifaire d'un lieu (backend/app/services/pricing.py).
enum CostStatus {
  /// Gratuité explicite (OSM `fee=no` ou vérifiée).
  free('free'),

  /// Montant réel connu.
  paid('paid'),

  /// Déclaré payant (OSM `fee=yes`), montant inconnu.
  paidUnknown('paid_unknown'),

  /// Montant par défaut de la catégorie : jamais un prix officiel.
  estimated('estimated'),

  /// Aucune information fiable.
  unknown('unknown');

  const CostStatus(this.code);

  final String code;

  static CostStatus? fromCode(String? code) {
    for (final status in values) {
      if (status.code == code) return status;
    }
    return null;
  }
}

/// Valeur accompagnée de sa provenance.
class SourcedValue<T> {
  const SourcedValue(this.value, this.origin, {this.basis});

  final T value;
  final ValueOrigin origin;

  /// Justification de la valeur (ex. « défaut de la catégorie musée »).
  final String? basis;

  /// Vrai pour une valeur réelle (OSM ou vérifiée), faux pour une estimation.
  bool get isFactual => origin == ValueOrigin.osm || origin == ValueOrigin.manual;
}

/// Horaires d'ouverture d'un lieu, avec leur provenance.
///
/// Les horaires OSM proviennent des contributeurs et peuvent être périmés ;
/// les horaires supposés ([ValueOrigin.assumed]) ne sont qu'une hypothèse de
/// la catégorie et ne sont jamais présentés comme confirmés.
class OpeningHoursInfo {
  const OpeningHoursInfo({required this.lines, required this.origin, this.basis});

  /// Lignes lisibles, par exemple « Tous les jours : 9 h – 17 h ».
  final List<String> lines;
  final ValueOrigin origin;
  final String? basis;

  bool get isAssumed => origin == ValueOrigin.assumed;
}
