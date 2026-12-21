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
    this.interests = '',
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

  /// Centres d'intérêt en texte libre (« art marocain, jardins calmes ») : encodés par le
  /// modèle d'IA du backend pour la similarité avec les lieux.
  final String interests;

  static const maxInterestsLength = 300;

  UserPreferences copyWith({
    Set<PlaceCategory>? categories,
    int? budgetMad,
    int? availableMinutes,
    VisitPace? pace,
    bool? preferPopular,
    bool? knownHoursOnly,
    String? interests,
  }) => UserPreferences(
    categories: categories ?? this.categories,
    budgetMad: budgetMad ?? this.budgetMad,
    availableMinutes: availableMinutes ?? this.availableMinutes,
    pace: pace ?? this.pace,
    preferPopular: preferPopular ?? this.preferPopular,
    knownHoursOnly: knownHoursOnly ?? this.knownHoursOnly,
    interests: interests ?? this.interests,
  );
}

/// Lieu recommandé, avec les raisons lisibles de ce choix.
class Recommendation {
  const Recommendation({
    required this.place,
    required this.score,
    required this.reasons,
    this.inPlan = true,
    this.similarity,
  });

  final Place place;

  /// Score relatif (0 à 1), utile pour l'ordre d'affichage uniquement.
  final double score;
  final List<String> reasons;

  /// Retenu dans le programme qui respecte le budget et le temps disponibles.
  final bool inPlan;

  /// Similarité cosinus avec les centres d'intérêt (mode IA sémantique uniquement).
  final double? similarity;
}

/// Méthode de classement utilisée par le service.
enum RecommendationMethod {
  /// Modèle Sentence Transformers et similarité cosinus (backend).
  semantic('IA sémantique (Sentence Transformers)'),

  /// Repli du backend : mots-clés, si le modèle est indisponible.
  keyword('Mots-clés (repli, modèle d’IA indisponible)'),

  /// Sans centres d'intérêt : notoriété, catégories et qualité (backend).
  popularity('Notoriété et préférences'),

  /// Simulation locale (hors ligne).
  local('Simulation locale');

  const RecommendationMethod(this.label);

  final String label;
}

/// Résultat d'une demande de recommandations.
class RecommendationResult {
  const RecommendationResult({required this.items, required this.method, this.warnings = const []});

  final List<Recommendation> items;
  final RecommendationMethod method;
  final List<String> warnings;

  /// Lieux retenus dans le programme (budget et temps respectés).
  List<Recommendation> get plan => [
    for (final item in items)
      if (item.inPlan) item,
  ];
}
