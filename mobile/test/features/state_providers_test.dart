import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';
import 'package:marrakech_tourisme/data/local/marrakech_places.dart';
import 'package:marrakech_tourisme/data/models/place.dart';
import 'package:marrakech_tourisme/data/models/sourced_value.dart';
import 'package:marrakech_tourisme/features/itinerary/itinerary_providers.dart';
import 'package:marrakech_tourisme/features/places/places_providers.dart';
import 'package:marrakech_tourisme/features/places/widgets/provenance.dart';

void main() {
  group('ExploreFilter', () {
    test('la recherche ignore la casse et les accents', () {
      const filter = ExploreFilter(query: 'MENARA');
      expect(filter.apply(marrakechPlaces).map((p) => p.id), ['jardins-menara']);
    });

    test('le filtre de catégorie ne garde que cette catégorie', () {
      const filter = ExploreFilter(category: PlaceCategory.cafe);
      final result = filter.apply(marrakechPlaces);
      expect(result, isNotEmpty);
      expect(result.every((p) => p.category == PlaceCategory.cafe), isTrue);
    });

    test('la recherche venant de l’accueil remplace les critères', () {
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final controller = container.read(exploreFilterProvider.notifier)
        ..setCategory(PlaceCategory.museum);

      controller.startSearch(query: 'souk');

      final filter = container.read(exploreFilterProvider);
      expect(filter.category, isNull);
      expect(filter.query, 'souk');
      expect(filter.showList, isTrue);
    });
  });

  group('Itinéraire', () {
    test('ajout, doublon, retrait et réordonnancement', () {
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final controller = container.read(itineraryProvider.notifier)
        ..add('a')
        ..add('b')
        ..add('a')
        ..add('c');
      expect(container.read(itineraryProvider), ['a', 'b', 'c']);

      controller.move(0, 2);
      expect(container.read(itineraryProvider), ['b', 'c', 'a']);

      expect(controller.toggle('c'), isFalse);
      expect(container.read(itineraryProvider), ['b', 'a']);
    });

    test('la synthèse additionne coûts et durées et signale les estimations', () async {
      final container = ProviderContainer(
        overrides: [placeRepositoryProvider.overrideWith((ref) => const LocalPlaceRepository())],
      );
      addTearDown(container.dispose);
      container.read(itineraryProvider.notifier)
        ..add('palais-bahia')
        ..add('jemaa-el-fna')
        ..add('inexistant');

      final summary = await container.read(itinerarySummaryProvider.future);

      expect(summary.stops.map((p) => p.id), ['palais-bahia', 'jemaa-el-fna']);
      expect(summary.totalCostMad, 100);
      expect(summary.visitMinutes, 75 + 60);
      expect(summary.walkingMinutes, greaterThan(0));
      expect(summary.containsEstimates, isTrue);
      expect(summary.pathFollowsStreets, isFalse);
      expect(summary.path, hasLength(2));
    });
  });

  test('les estimations sont marquées « ≈ » et les manques explicites', () {
    final bahia = marrakechPlaces.firstWhere((p) => p.id == 'palais-bahia');
    final jemaa = marrakechPlaces.firstWhere((p) => p.id == 'jemaa-el-fna');

    expect(ProvenanceText.cost(bahia.cost), '≈ 100 MAD');
    expect(ProvenanceText.cost(jemaa.cost), 'Gratuit (estimé)');
    expect(ProvenanceText.duration(bahia.visitDuration), '≈ 1 h 15');
    expect(ProvenanceText.cost(null), 'Non renseigné');
  });

  test('une valeur réelle (OSM) s’affiche sans « ≈ »', () {
    const osm = SourcedValue(100, ValueOrigin.osm, basis: 'charge=100 MAD');
    expect(ProvenanceText.cost(osm), '100 MAD');
    expect(ProvenanceText.explanation(osm), startsWith('Donnée OpenStreetMap'));
  });
}
