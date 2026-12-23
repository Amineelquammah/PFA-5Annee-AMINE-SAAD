import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/data/services/itinerary_service.dart';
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

    test(
      'un itinéraire calculé par le backend remplace l’estimation tant que l’ordre est le même',
      () async {
        final container = ProviderContainer(
          overrides: [placeRepositoryProvider.overrideWith((ref) => const LocalPlaceRepository())],
        );
        addTearDown(container.dispose);
        container.read(itineraryProvider.notifier)
          ..add('palais-bahia')
          ..add('jemaa-el-fna');
        container
            .read(routePlanProvider.notifier)
            .set(
              const ItineraryPlan(
                placeIds: ['palais-bahia', 'jemaa-el-fna'],
                path: [GeoPoint(31.62, -7.98), GeoPoint(31.621, -7.985), GeoPoint(31.625, -7.989)],
                distanceKm: 1.4,
                walkingMinutes: 19,
                followsStreets: true,
                methodLabel: 'Trajets à pied OSRM',
                visitMinutes: 150,
                totalMinutes: 169,
                costMad: 110,
              ),
            );

        var summary = await container.read(itinerarySummaryProvider.future);
        expect(summary.pathFollowsStreets, isTrue);
        expect(summary.path, hasLength(3));
        expect(summary.distanceKm, 1.4);
        expect(summary.walkingMinutes, 19);
        expect(summary.visitMinutes, 150);
        expect(summary.totalCostMad, 110);
        expect(summary.totalMinutes, 169);
        expect(summary.routeLabel, 'Trajets à pied OSRM');

        container.read(itineraryProvider.notifier).move(0, 1);
        summary = await container.read(itinerarySummaryProvider.future);
        expect(summary.pathFollowsStreets, isFalse);
        expect(summary.totalCostMad, 100);
        expect(summary.totalMinutes, summary.visitMinutes + summary.walkingMinutes);
        expect(summary.routeLabel, isNull);
      },
    );
  });

  test('les estimations sont marquées « ≈ » et les manques explicites', () {
    final bahia = marrakechPlaces.firstWhere((p) => p.id == 'palais-bahia');
    final jemaa = marrakechPlaces.firstWhere((p) => p.id == 'jemaa-el-fna');

    expect(ProvenanceText.price(bahia), 'Tarif estimé : ≈ 100 MAD');
    // Une estimation à 0 MAD n'est pas une gratuité confirmée.
    expect(ProvenanceText.price(jemaa), 'Tarif non renseigné');
    expect(ProvenanceText.duration(bahia.visitDuration), '≈ 1 h 15');
  });

  test('une valeur réelle (OSM) s’affiche sans « ≈ »', () {
    const osm = SourcedValue(100, ValueOrigin.osm, basis: 'charge=100 MAD');
    const place = Place(
      id: '7',
      name: 'Palais Bahia',
      category: PlaceCategory.monument,
      location: GeoPoint(31.62, -7.98),
      cost: osm,
    );
    expect(ProvenanceText.price(place), '100 MAD');
    expect(ProvenanceText.explanation(osm), startsWith('Donnée OpenStreetMap'));
  });
}
