import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/utils/formatters.dart';
import '../api/api_client.dart';
import '../api/api_exception.dart';
import '../models/place.dart';
import '../models/place_json.dart';
import '../models/sourced_value.dart';
import '../models/user_preferences.dart';
import '../repositories/place_repository.dart';

/// Calcul des recommandations à partir des préférences du visiteur.
///
/// - [ApiRecommendationService] (par défaut) : `POST /api/v1/recommendations`, IA sémantique du
///   backend (Sentence Transformers), score hybride et contraintes de budget et de temps ;
/// - [LocalRecommendationService] : simulation locale (tests, démonstration hors ligne).
abstract interface class RecommendationService {
  /// Vrai si les résultats sont simulés localement (affiché à l'utilisateur).
  bool get isSimulated;

  Future<RecommendationResult> recommend(UserPreferences preferences);
}

/// Recommandations du backend (schémas `backend/app/schemas/recommendation.py`).
class ApiRecommendationService implements RecommendationService {
  const ApiRecommendationService(this._api);

  final ApiClient _api;

  /// Le premier appel charge le modèle d'IA côté serveur (quelques secondes).
  static const timeout = Duration(seconds: 30);
  static const limit = 20;

  @override
  bool get isSimulated => false;

  static Map<String, Object?> requestBody(UserPreferences preferences) {
    final interests = preferences.interests.trim();
    return {
      if (interests.isNotEmpty)
        'interests': interests.length > UserPreferences.maxInterestsLength
            ? interests.substring(0, UserPreferences.maxInterestsLength)
            : interests,
      'categories': [for (final category in preferences.categories) category.code],
      'budget_mad': preferences.budgetMad,
      'available_minutes': preferences.availableMinutes,
      'pace': preferences.pace.name,
      'prefer_popular': preferences.preferPopular,
      'known_hours_only': preferences.knownHoursOnly,
      'limit': limit,
    };
  }

  @override
  Future<RecommendationResult> recommend(UserPreferences preferences) async {
    final response = await _api.postJson(
      '/api/v1/recommendations',
      requestBody(preferences),
      timeout: timeout,
    );
    return parse(response.body);
  }

  static RecommendationResult parse(Map<String, dynamic> body) {
    try {
      final method = switch (body['method']) {
        'semantic' => RecommendationMethod.semantic,
        'keyword' => RecommendationMethod.keyword,
        'popularity' => RecommendationMethod.popularity,
        final other => throw InvalidResponseException('Méthode inconnue : $other'),
      };
      return RecommendationResult(
        method: method,
        warnings: (body['warnings'] as List<dynamic>).cast<String>(),
        items: [
          for (final item in (body['items'] as List<dynamic>).cast<Map<String, dynamic>>())
            Recommendation(
              place: PlaceJson.fromJson(item['place'] as Map<String, dynamic>),
              score: (item['score'] as num).toDouble(),
              reasons: (item['reasons'] as List<dynamic>).cast<String>(),
              inPlan: item['in_plan'] as bool,
              similarity: (item['semantic_similarity'] as num?)?.toDouble(),
            ),
        ],
      );
    } on TypeError catch (error) {
      throw InvalidResponseException('Recommandations mal formées : $error');
    }
  }
}

/// Simulation locale : filtre, note puis sélectionne les lieux dans la limite
/// du budget et du temps disponibles. Ce n'est pas l'algorithme du projet.
class LocalRecommendationService implements RecommendationService {
  const LocalRecommendationService(this._places);

  final PlaceRepository _places;

  /// Part du temps disponible consacrée aux visites, selon le rythme
  /// (le reste couvre les trajets et les pauses).
  static double visitTimeShare(VisitPace pace) => switch (pace) {
    VisitPace.relaxed => 0.6,
    VisitPace.balanced => 0.75,
    VisitPace.intense => 0.9,
  };

  /// Durée retenue quand un lieu n'a pas de durée estimée.
  static const fallbackDurationMinutes = 60;

  @override
  bool get isSimulated => true;

  @override
  Future<RecommendationResult> recommend(UserPreferences preferences) async {
    final places = await _places.fetchPlaces();
    final wanted = preferences.categories;

    final candidates = [
      for (final place in places)
        if (wanted.isEmpty || wanted.contains(place.category))
          if (!preferences.knownHoursOnly ||
              (place.openingHours != null && !place.openingHours!.isAssumed))
            _score(place, preferences),
    ]..sort((a, b) => b.score.compareTo(a.score));

    final timeLimit = (preferences.availableMinutes * visitTimeShare(preferences.pace)).round();
    var budgetLeft = preferences.budgetMad;
    var timeLeft = timeLimit;
    final selected = <Recommendation>[];
    for (final candidate in candidates) {
      final cost = candidate.place.knownCost?.value ?? 0;
      if (preferences.budgetMad == 0 && candidate.place.price == CostStatus.paidUnknown) continue;
      final duration = candidate.place.visitDuration?.value ?? fallbackDurationMinutes;
      if (cost > budgetLeft || duration > timeLeft) continue;
      budgetLeft -= cost;
      timeLeft -= duration;
      selected.add(candidate);
    }
    return RecommendationResult(items: selected, method: RecommendationMethod.local);
  }

  Recommendation _score(Place place, UserPreferences preferences) {
    var score = 0.4;
    final reasons = <String>[];

    if (preferences.categories.contains(place.category)) {
      score += 0.3;
      reasons.add('Catégorie préférée : ${place.category.pluralLabel.toLowerCase()}');
    }
    if (place.isPopular) {
      if (preferences.preferPopular) score += 0.2;
      reasons.add('Lieu incontournable de Marrakech');
    }

    if (place.price == CostStatus.free) score += 0.05;
    final cost = place.knownCost?.value;
    reasons.add(switch (place.price) {
      CostStatus.free => 'Accès gratuit',
      CostStatus.paid => 'Tarif : $cost MAD',
      CostStatus.estimated => 'Tarif estimé : environ $cost MAD',
      CostStatus.paidUnknown => 'Payant : tarif non renseigné',
      CostStatus.unknown => 'Tarif non renseigné',
    });

    final duration = place.visitDuration;
    if (duration == null) {
      reasons.add('Durée inconnue : ${Formatters.duration(fallbackDurationMinutes)} prévues');
    } else {
      reasons.add('≈ ${Formatters.duration(duration.value)} de visite');
      if (preferences.pace == VisitPace.intense && duration.value <= 45) score += 0.05;
      if (preferences.pace == VisitPace.relaxed && duration.value >= 60) score += 0.05;
    }

    return Recommendation(place: place, score: score.clamp(0, 1).toDouble(), reasons: reasons);
  }
}

final recommendationServiceProvider = Provider<RecommendationService>(
  (ref) => ApiRecommendationService(ref.watch(apiClientProvider)),
);
