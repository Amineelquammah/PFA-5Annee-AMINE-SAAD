import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../data/models/place.dart';
import '../../data/repositories/place_repository.dart';

/// Catalogue complet. Pas de nouvelle tentative automatique : les écrans
/// proposent un bouton « Réessayer » (`ref.invalidate(placesProvider)`).
final placesProvider = FutureProvider<List<Place>>(
  (ref) => ref.watch(placeRepositoryProvider).fetchPlaces(),
  retry: (retryCount, error) => null,
);

/// Un lieu par identifiant, avec son détail complet (description, adresse, horaires…) ;
/// `null` s'il n'existe pas dans le catalogue.
final placeByIdProvider = FutureProvider.family<Place?, String>(
  (ref, id) => ref.watch(placeRepositoryProvider).fetchPlace(id),
  retry: (retryCount, error) => null,
);

/// Nombre de lieux actifs par catégorie (`GET /api/v1/categories`).
final categoryCountsProvider = FutureProvider<Map<PlaceCategory, int>>(
  (ref) => ref.watch(placeRepositoryProvider).fetchCategoryCounts(),
  retry: (retryCount, error) => null,
);

/// Critères de l'écran Explorer, partagés avec l'accueil (recherche, catégories).
class ExploreFilter {
  const ExploreFilter({this.category, this.query = '', this.showList = false, this.focusedPlaceId});

  /// Catégorie choisie ; `null` = toutes.
  final PlaceCategory? category;
  final String query;

  /// Affichage en liste plutôt que sur la carte.
  final bool showList;

  /// Lieu à mettre en évidence sur la carte.
  final String? focusedPlaceId;

  bool get isActive => category != null || query.trim().isNotEmpty;

  /// Applique la catégorie et la recherche (insensible à la casse et aux accents).
  List<Place> apply(List<Place> places) {
    final needle = normalize(query.trim());
    return [
      for (final place in places)
        if (category == null || place.category == category)
          if (needle.isEmpty ||
              normalize(place.name).contains(needle) ||
              normalize(place.category.label).contains(needle) ||
              normalize(place.address ?? '').contains(needle))
            place,
    ];
  }

  /// Minuscules sans accents, pour la recherche.
  static String normalize(String text) {
    const from = 'àâäáãçéèêëíìîïñóòôöõúùûüÿœ';
    const to = 'aaaaaceeeeiiiinooooouuuuyœ';
    final buffer = StringBuffer();
    for (final char in text.toLowerCase().split('')) {
      final index = from.indexOf(char);
      buffer.write(index < 0 ? char : to[index]);
    }
    return buffer.toString().replaceAll('œ', 'oe').replaceAll('’', "'");
  }
}

class ExploreFilterController extends Notifier<ExploreFilter> {
  @override
  ExploreFilter build() => const ExploreFilter();

  void setCategory(PlaceCategory? category) =>
      state = ExploreFilter(category: category, query: state.query, showList: state.showList);

  void setQuery(String query) =>
      state = ExploreFilter(category: state.category, query: query, showList: state.showList);

  void setShowList(bool showList) => state = ExploreFilter(
    category: state.category,
    query: state.query,
    showList: showList,
    focusedPlaceId: state.focusedPlaceId,
  );

  /// Ouvre la carte centrée sur un lieu, sans filtre qui pourrait le masquer.
  void focusOnMap(String placeId) => state = ExploreFilter(focusedPlaceId: placeId);

  void clearFocus() =>
      state = ExploreFilter(category: state.category, query: state.query, showList: state.showList);

  /// Nouvelle recherche venant de l'accueil : remplace les critères.
  void startSearch({String query = '', PlaceCategory? category}) =>
      state = ExploreFilter(query: query, category: category, showList: query.trim().isNotEmpty);

  void reset() => state = ExploreFilter(showList: state.showList);
}

final exploreFilterProvider = NotifierProvider<ExploreFilterController, ExploreFilter>(
  ExploreFilterController.new,
);

/// Lieux visibles dans Explorer selon les critères courants.
final filteredPlacesProvider = FutureProvider<List<Place>>((ref) async {
  final places = await ref.watch(placesProvider.future);
  return ref.watch(exploreFilterProvider).apply(places);
}, retry: (retryCount, error) => null);
