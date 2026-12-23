import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/core/utils/formatters.dart';
import 'package:marrakech_tourisme/data/models/place.dart';
import 'package:marrakech_tourisme/data/models/sourced_value.dart';
import 'package:marrakech_tourisme/data/models/user_preferences.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';
import 'package:marrakech_tourisme/data/services/geo_distance.dart';
import 'package:marrakech_tourisme/data/services/recommendation_service.dart';
import 'package:marrakech_tourisme/data/services/route_services.dart';

Place _place(
  String id, {
  PlaceCategory category = PlaceCategory.museum,
  GeoPoint location = marrakechCenter,
  int? cost = 50,
  int? duration = 60,
  OpeningHoursInfo? hours,
  bool popular = false,
}) => Place(
  id: id,
  name: id,
  category: category,
  location: location,
  cost: cost == null ? null : SourcedValue(cost, ValueOrigin.estimated),
  visitDuration: duration == null ? null : SourcedValue(duration, ValueOrigin.estimated),
  openingHours: hours,
  isPopular: popular,
);

void main() {
  group('LocalRecommendationService (simulation)', () {
    test('se déclare simulé', () {
      expect(const LocalRecommendationService(LocalPlaceRepository()).isSimulated, isTrue);
    });

    test('respecte le budget et le temps disponibles', () async {
      final service = LocalRecommendationService(
        LocalPlaceRepository([
          _place('a', cost: 100, duration: 60),
          _place('b', cost: 100, duration: 60),
          _place('c', cost: 100, duration: 60),
        ]),
      );

      final result = (await service.recommend(
        const UserPreferences(budgetMad: 250, availableMinutes: 600, pace: VisitPace.intense),
      )).items;

      expect(result, hasLength(2));
    });

    test('ne propose que les catégories choisies', () async {
      final service = LocalRecommendationService(
        LocalPlaceRepository([
          _place('musee', category: PlaceCategory.museum),
          _place('jardin', category: PlaceCategory.garden),
        ]),
      );

      final result = (await service.recommend(
        const UserPreferences(categories: {PlaceCategory.garden}, budgetMad: 1000),
      )).items;

      expect(result.map((r) => r.place.id), ['jardin']);
      expect(result.single.reasons.first, contains('Catégorie préférée'));
    });

    test('peut écarter les horaires inconnus ou supposés', () async {
      final service = LocalRecommendationService(
        LocalPlaceRepository([
          _place(
            'osm',
            hours: const OpeningHoursInfo(lines: ['9 h – 17 h'], origin: ValueOrigin.osm),
          ),
          _place(
            'suppose',
            hours: const OpeningHoursInfo(lines: ['9 h – 18 h'], origin: ValueOrigin.assumed),
          ),
          _place('inconnu'),
        ]),
      );

      final result = (await service.recommend(
        const UserPreferences(knownHoursOnly: true, budgetMad: 1000, availableMinutes: 600),
      )).items;

      expect(result.map((r) => r.place.id), ['osm']);
    });

    test('un lieu payant sans tarif connu est écarté par un budget nul', () async {
      const paid = Place(
        id: 'fee-yes',
        name: 'fee-yes',
        category: PlaceCategory.garden,
        location: GeoPoint(31.64, -8),
        costStatus: CostStatus.paidUnknown,
      );
      const service = LocalRecommendationService(LocalPlaceRepository([paid]));

      expect((await service.recommend(const UserPreferences(budgetMad: 0))).items, isEmpty);
      final kept = (await service.recommend(const UserPreferences(budgetMad: 50))).items.single;
      expect(kept.reasons, contains('Payant : tarif non renseigné'));
    });

    test('un budget nul ne garde que les lieux gratuits', () async {
      final service = LocalRecommendationService(
        LocalPlaceRepository([_place('payant', cost: 50), _place('gratuit', cost: 0)]),
      );

      final result = (await service.recommend(const UserPreferences(budgetMad: 0))).items;

      expect(result.map((r) => r.place.id), ['gratuit']);
    });
  });

  group('StraightLineOrderOptimizer', () {
    test('garde le premier lieu et visite ensuite le plus proche', () async {
      final start = _place('depart', location: const GeoPoint(31.60, -8.00));
      final far = _place('loin', location: const GeoPoint(31.70, -8.00));
      final near = _place('proche', location: const GeoPoint(31.61, -8.00));

      final ordered = await const StraightLineOrderOptimizer().optimizeOrder([start, far, near]);

      expect(ordered.map((p) => p.id), ['depart', 'proche', 'loin']);
    });

    test('annonce une estimation à vol d’oiseau', () {
      expect(const StraightLineOrderOptimizer().methodLabel, contains('vol d’oiseau'));
    });
  });

  group('StraightLineGeometry', () {
    test('relie les étapes dans l’ordre et estime la marche', () {
      final a = _place('a', location: const GeoPoint(31.62, -7.99));
      final b = _place('b', location: const GeoPoint(31.63, -7.99));
      const geometry = StraightLineGeometry();

      expect(geometry.followsStreets, isFalse);
      expect(geometry.pathFor([a, b]), [a.location, b.location]);
      expect(geometry.distanceKm([a, b]), closeTo(1.11, 0.01));
      // 1,11 km × 1,3 à 4,5 km/h ≈ 19 min.
      expect(geometry.walkingMinutes([a, b]), 19);
    });
  });

  test('distance à vol d’oiseau nulle pour un même point', () {
    expect(straightLineKm(marrakechCenter, marrakechCenter), 0);
  });

  test('mises en forme', () {
    expect(Formatters.duration(45), '45 min');
    expect(Formatters.duration(60), '1 h');
    expect(Formatters.duration(150), '2 h 30');
    expect(Formatters.cost(0), 'Gratuit');
    expect(Formatters.cost(70), '70 MAD');
    expect(Formatters.distance(0.85), '850 m');
    expect(Formatters.distance(2.4), '2,4 km');
  });
}
