import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../data/models/place.dart';
import '../../data/models/user_preferences.dart';
import '../../data/services/recommendation_service.dart';

/// Préférences du visiteur, partagées par l'écran Préférences et l'onglet
/// « Pour vous ». Conservées en mémoire pendant la session uniquement.
class PreferencesController extends Notifier<UserPreferences> {
  @override
  UserPreferences build() => const UserPreferences();

  void toggleCategory(PlaceCategory category) {
    final next = {...state.categories};
    if (!next.remove(category)) next.add(category);
    state = state.copyWith(categories: next);
  }

  void setBudget(int mad) => state = state.copyWith(budgetMad: mad);

  void setAvailableMinutes(int minutes) => state = state.copyWith(availableMinutes: minutes);

  void setPace(VisitPace pace) => state = state.copyWith(pace: pace);

  void setPreferPopular(bool value) => state = state.copyWith(preferPopular: value);

  void setKnownHoursOnly(bool value) => state = state.copyWith(knownHoursOnly: value);

  void setInterests(String value) => state = state.copyWith(interests: value);

  void reset() => state = const UserPreferences();
}

final preferencesProvider = NotifierProvider<PreferencesController, UserPreferences>(
  PreferencesController.new,
);

/// Résultat de la dernière génération : `null` tant que rien n'a été demandé.
class RecommendationsController extends AsyncNotifier<RecommendationResult?> {
  @override
  Future<RecommendationResult?> build() async => null;

  Future<void> generate() async {
    final service = ref.read(recommendationServiceProvider);
    final preferences = ref.read(preferencesProvider);
    state = const AsyncLoading();
    state = await AsyncValue.guard(() => service.recommend(preferences));
  }
}

final recommendationsProvider =
    AsyncNotifierProvider<RecommendationsController, RecommendationResult?>(
      RecommendationsController.new,
      retry: (retryCount, error) => null,
    );
