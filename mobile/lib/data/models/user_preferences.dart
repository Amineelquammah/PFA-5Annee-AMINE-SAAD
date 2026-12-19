import 'place.dart';

/// Rythme de visite souhaité.
enum VisitPace {
  relaxed('Détendu', 'Pauses fréquentes, peu de lieux'),
  balanced('Équilibré', 'Un rythme confortable'),
  intense('Soutenu', 'Le plus de lieux possible');

  const VisitPace(this.label, this.hint);

  final String label;
  final String hint;
}

/// Préférences saisies par le visiteur (aucune donnée personnelle).
class UserPreferences {
  const UserPreferences({
    this.categories = const {},
    this.budgetMad = defaultBudgetMad,
    this.availableMinutes = defaultAvailableMinutes,
    this.pace = VisitPace.balanced,
    this.preferPopular = true,
    this.knownHoursOnly = false,
  });

  static const defaultBudgetMad = 300;
  static const defaultAvailableMinutes = 240;
  static const maxBudgetMad = 1000;
  static const minAvailableMinutes = 60;
  static const maxAvailableMinutes = 600;

  /// Catégories préférées ; vide = toutes les catégories.
  final Set<PlaceCategory> categories;

  /// Budget total pour les entrées et repas, en dirhams.
  final int budgetMad;

  /// Temps disponible pour les visites, en minutes.
  final int availableMinutes;
  final VisitPace pace;

  /// Mettre en avant les lieux les plus connus.
  final bool preferPopular;

  /// Écarter les lieux dont les horaires ne sont connus que par hypothèse.
  final bool knownHoursOnly;

  UserPreferences copyWith({
    Set<PlaceCategory>? categories,
    int? budgetMad,
    int? availableMinutes,
    VisitPace? pace,
    bool? preferPopular,
    bool? knownHoursOnly,
  }) => UserPreferences(
    categories: categories ?? this.categories,
    budgetMad: budgetMad ?? this.budgetMad,
    availableMinutes: availableMinutes ?? this.availableMinutes,
    pace: pace ?? this.pace,
    preferPopular: preferPopular ?? this.preferPopular,
    knownHoursOnly: knownHoursOnly ?? this.knownHoursOnly,
  );
}

/// Lieu recommandé, avec les raisons lisibles de ce choix.
class Recommendation {
  const Recommendation({required this.place, required this.score, required this.reasons});

  final Place place;

  /// Score relatif (0 à 1), utile pour l'ordre d'affichage uniquement.
  final double score;
  final List<String> reasons;
}
