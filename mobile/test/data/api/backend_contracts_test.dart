import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/data/api/api_client.dart';
import 'package:marrakech_tourisme/data/api/api_exception.dart';
import 'package:marrakech_tourisme/data/models/place.dart';
import 'package:marrakech_tourisme/data/models/place_json.dart';
import 'package:marrakech_tourisme/data/models/sourced_value.dart';
import 'package:marrakech_tourisme/data/models/user_preferences.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';
import 'package:marrakech_tourisme/data/services/itinerary_service.dart';
import 'package:marrakech_tourisme/data/services/recommendation_service.dart';
import 'package:marrakech_tourisme/features/recommendations/recommendations_providers.dart';

import '../../helpers/fakes.dart';

/// Contrats réels du backend (backend/app/schemas/*.py), relevés sur l'API en fonctionnement.
const summaryJson = {
  'id': 1,
  'place_id': 'osm:node/4595271890',
  'name': 'Musée de la Musique',
  'name_fr': null,
  'name_ar': 'متحف المواسين',
  'category': {'code': 'museum', 'name_fr': 'Musées et galeries', 'icon': 'museum'},
  'latitude': 31.6293595,
  'longitude': -7.9887794,
  'cost_mad': {'value': 50.0, 'origin': 'estimated', 'basis': 'défaut de la catégorie museum'},
  'cost_status': 'estimated',
  'visit_duration_min': {'value': 60.0, 'origin': 'estimated', 'basis': null},
  'hours_status': 'osm_parsed',
  'rank': 1,
  'rank_score': 0.8375,
  'notoriety': 0.65,
  'tourism_relevance': 'core',
  'distance_m': null,
};

const _open = [
  {'start': '10:00', 'end': '19:00', 'state': 'open'},
];

const detailJson = {
  ...summaryJson,
  'description': null,
  'address': {
    'street': 'Derb Hammam',
    'housenumber': '5',
    'postcode': '40000',
    'city': 'Marrakech',
  },
  'opening_hours': {
    'origin': 'osm',
    'raw': 'Mo-Sa 10:00-19:00',
    'weekly': {
      'mo': _open,
      'tu': _open,
      'we': _open,
      'th': _open,
      'fr': _open,
      'sa': _open,
      'su': <Object>[],
    },
    'is_24_7': false,
    'basis': 'tag opening_hours OSM',
  },
  'data_quality': 0.9,
  'website': 'https://museedelamusique.ma/',
  'phone': '+212 7 77 76 77 46',
  'wikipedia': 'en:Mouassine Museum',
  'cuisine': null,
};

ApiClient _client(FakeHttpAdapter adapter) =>
    ApiClient(Dio(BaseOptions(baseUrl: 'http://10.0.2.2:8001'))..httpClientAdapter = adapter);

void main() {
  group('PlaceJson', () {
    test('convertit un PoiDetail réel', () {
      final place = PlaceJson.fromJson(detailJson);

      expect(place.id, '1');
      expect(place.category, PlaceCategory.museum);
      expect(place.location, const GeoPoint(31.6293595, -7.9887794));
      expect(place.cost?.value, 50);
      expect(place.cost?.origin, ValueOrigin.estimated);
      expect(place.cost?.isFactual, isFalse);
      expect(place.visitDuration?.value, 60);
      expect(place.address, '5 Derb Hammam, 40000 Marrakech');
      expect(place.isPopular, isTrue);
      expect(place.rank, 1);
      expect(place.website, 'https://museedelamusique.ma/');
      expect(place.openingHours?.origin, ValueOrigin.osm);
      expect(place.openingHours?.lines, ['Lun – Sam : 10 h – 19 h', 'Dim : fermé']);
    });

    test('un résumé sans détail laisse les champs facultatifs vides', () {
      final place = PlaceJson.fromJson({...summaryJson, 'cost_mad': null, 'notoriety': 0.1});
      expect(place.cost, isNull);
      expect(place.address, isNull);
      expect(place.openingHours, isNull);
      expect(place.isPopular, isFalse);
    });

    test('horaires supposés, 24 h/24 et minutes', () {
      final assumed = PlaceJson.hoursFromJson({
        'origin': 'assumed',
        'raw': 'Mo-Su 09:30-17:00',
        'weekly': {
          for (final d in ['mo', 'tu', 'we', 'th', 'fr', 'sa', 'su'])
            d: [
              {'start': '09:30', 'end': '17:00', 'state': 'open'},
            ],
        },
        'is_24_7': false,
      });
      expect(assumed?.isAssumed, isTrue);
      expect(assumed?.lines, ['Lun – Dim : 9 h 30 – 17 h']);

      final always = PlaceJson.hoursFromJson({'origin': 'osm', 'raw': '24/7', 'is_24_7': true});
      expect(always?.lines, ['Ouvert 24 h/24, 7 j/7']);
    });

    test('statut tarifaire du backend, et repli sans ce champ', () {
      Place read(String? status, Map<String, Object?>? cost) =>
          PlaceJson.fromJson({...summaryJson, 'cost_status': status, 'cost_mad': cost});
      const zeroOsm = {'value': 0.0, 'origin': 'osm', 'basis': 'tag fee=no'};
      const zeroEstimated = {'value': 0.0, 'origin': 'estimated', 'basis': null};

      expect(PlaceJson.fromJson(summaryJson).price, CostStatus.estimated);
      expect(read('paid_unknown', null).price, CostStatus.paidUnknown);
      expect(read('paid_unknown', null).knownCost, isNull);
      expect(read('free', zeroOsm).price, CostStatus.free);
      expect(read('unknown', null).price, CostStatus.unknown);
      expect(read(null, zeroOsm).price, CostStatus.free);
      expect(read(null, zeroEstimated).price, CostStatus.unknown);
      expect(read(null, null).price, CostStatus.unknown);
    });

    test('horaires saisonniers sans grille : valeur OSM brute', () {
      final hours = PlaceJson.hoursFromJson({
        'origin': 'osm',
        'raw': 'Oct-Apr: 08:00-17:30; May-Sep: 08:00-18:00',
        'weekly': null,
        'is_24_7': false,
      });
      expect(hours?.origin, ValueOrigin.osm);
      expect(hours?.lines, ['Oct-Apr: 08:00-17:30; May-Sep: 08:00-18:00']);
    });

    test('adresse : seulement les éléments présents, jamais inventée', () {
      expect(
        PlaceJson.formatAddress({'street': 'Rue Mouassine', 'city': 'Marrakech'}),
        'Rue Mouassine, Marrakech',
      );
      expect(PlaceJson.formatAddress({'street': 'Bab Agnou'}), 'Bab Agnou');
      expect(PlaceJson.formatAddress({'postcode': '40000'}), '40000');
      expect(PlaceJson.formatAddress(const {}), isNull);
      expect(PlaceJson.formatAddress(null), isNull);
    });

    test('les 9 codes du backend correspondent à une catégorie', () {
      const codes = [
        'monument',
        'museum',
        'garden_park',
        'souk_craft',
        'restaurant',
        'cafe',
        'hammam_spa',
        'square_viewpoint',
        'religious_site',
      ];
      expect(codes.map(PlaceCategory.fromCode), everyElement(isNotNull));
      expect(PlaceCategory.values, hasLength(9));
    });

    test('un lieu mal formé lève InvalidResponseException', () {
      expect(
        () => PlaceJson.fromJson({...summaryJson, 'latitude': 'nord'}),
        throwsA(isA<InvalidResponseException>()),
      );
    });
  });

  group('ApiPlaceRepository', () {
    test('lit le catalogue paginé et le détail (404 = null)', () async {
      final adapter = FakeHttpAdapter((options) async {
        final body = switch (options.path) {
          '/api/v1/pois' => {
            'total': 1,
            'limit': 200,
            'offset': 0,
            'items': [summaryJson],
          },
          '/api/v1/pois/1' => detailJson,
          _ => null,
        };
        return jsonBody(body == null ? 404 : 200, body ?? {'detail': 'Lieu introuvable'});
      });
      final repository = ApiPlaceRepository(_client(adapter));

      final places = await repository.fetchPlaces();
      expect(places.single.name, 'Musée de la Musique');
      expect(adapter.requests.first.queryParameters, {'limit': 200, 'offset': 0});

      expect((await repository.fetchPlace('1'))?.website, 'https://museedelamusique.ma/');
      expect(await repository.fetchPlace('999'), isNull);
      expect(await repository.fetchPlace('palais-bahia'), isNull);
    });

    test('un serveur injoignable lève NetworkException', () async {
      final repository = ApiPlaceRepository(
        _client(FakeHttpAdapter.failing(DioExceptionType.connectionError)),
      );
      expect(repository.fetchPlaces(), throwsA(isA<NetworkException>()));
    });
  });

  group('ApiRecommendationService', () {
    test('envoie les préférences au format RecommendationRequest', () {
      final body = ApiRecommendationService.requestBody(
        const UserPreferences(
          categories: {PlaceCategory.garden, PlaceCategory.hammam},
          budgetMad: 200,
          availableMinutes: 180,
          pace: VisitPace.relaxed,
          interests: '  jardins calmes  ',
        ),
      );
      expect(body['interests'], 'jardins calmes');
      expect(body['categories'], unorderedEquals(['garden_park', 'hammam_spa']));
      expect(body['budget_mad'], 200);
      expect(body['available_minutes'], 180);
      expect(body['pace'], 'relaxed');
      expect(body['prefer_popular'], isTrue);
      expect(body['known_hours_only'], isFalse);
      expect(body['limit'], 20);
      expect(
        ApiRecommendationService.requestBody(const UserPreferences()),
        isNot(contains('interests')),
      );
    });

    test('convertit RecommendationResponse (POST, délai long)', () async {
      final adapter = FakeHttpAdapter(
        (options) async => jsonBody(200, {
          'method': 'semantic',
          'model': 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',
          'items': [
            {
              'place': summaryJson,
              'score': 0.74,
              'semantic_similarity': 0.75,
              'in_plan': true,
              'reasons': ['Proche de vos centres d\'intérêt (similarité 0,75)'],
            },
            {
              'place': {...summaryJson, 'id': 2},
              'score': 0.5,
              'semantic_similarity': 0.4,
              'in_plan': false,
              'reasons': <String>[],
            },
          ],
          'plan': {
            'place_ids': [1],
            'total_cost_mad': 50.0,
            'total_visit_min': 60,
            'budget_mad': 100.0,
            'visit_time_min': 135,
          },
          'warnings': <String>[],
        }),
      );
      final service = ApiRecommendationService(_client(adapter));

      final result = await service.recommend(const UserPreferences(interests: 'musique'));

      final request = adapter.requests.single;
      expect(request.method, 'POST');
      expect(request.path, '/api/v1/recommendations');
      expect(request.receiveTimeout, ApiRecommendationService.timeout);
      expect(service.isSimulated, isFalse);
      expect(result.method, RecommendationMethod.semantic);
      expect(result.items, hasLength(2));
      expect(result.items.first.similarity, 0.75);
      expect(result.plan.map((r) => r.place.id), ['1']);
    });

    test('« Seulement les horaires connus » est transmis au backend', () async {
      final adapter = FakeHttpAdapter(
        (options) async =>
            jsonBody(200, {'method': 'popularity', 'items': <Object>[], 'warnings': <String>[]}),
      );
      final container = ProviderContainer(
        overrides: [
          recommendationServiceProvider.overrideWithValue(
            ApiRecommendationService(_client(adapter)),
          ),
        ],
      );
      addTearDown(container.dispose);

      for (final value in [true, false]) {
        container.read(preferencesProvider.notifier).setKnownHoursOnly(value);
        await container.read(recommendationsProvider.notifier).generate();
        expect(container.read(recommendationsProvider).hasError, isFalse);
        final body = adapter.requests.last.data as Map<String, Object?>;
        expect(body['known_hours_only'], value);
      }
    });

    test('mode de repli et avertissements', () {
      final result = ApiRecommendationService.parse({
        'method': 'keyword',
        'items': <Object>[],
        'warnings': [
          'Modèle d\'IA ou embeddings indisponibles : pertinence calculée par mots-clés',
        ],
      });
      expect(result.method, RecommendationMethod.keyword);
      expect(result.warnings, hasLength(1));
    });
  });

  group('ApiItineraryService', () {
    test('envoie poi_ids et convertit ItineraryResponse', () async {
      final adapter = FakeHttpAdapter(
        (options) async => jsonBody(200, {
          'routing_provider': 'osrm',
          'start': [31.62, -7.99],
          'return_to_start': false,
          'stops': [
            {
              'position': 1,
              'place': {...summaryJson, 'id': 2},
            },
            {'position': 2, 'place': summaryJson},
          ],
          'return_leg_distance_m': null,
          'return_leg_duration_s': null,
          'total_distance_m': 1250.0,
          'total_travel_s': 960.0,
          'total_visit_min': 120,
          'total_duration_min': 136,
          'total_cost_mad': 100.0,
          'geometry': [
            [31.62, -7.99],
            [31.625, -7.985],
            [31.63, -7.98],
          ],
          'algorithm': {'method': 'nearest_neighbor+2opt', 'improvement_pct': 1.5},
          'warnings': <String>[],
        }),
      );
      final service = ApiItineraryService(_client(adapter));
      final places = [
        PlaceJson.fromJson(summaryJson),
        PlaceJson.fromJson({...summaryJson, 'id': 2}),
      ];

      final plan = await service.plan(places);

      expect(adapter.requests.single.data, {
        'poi_ids': [1, 2],
      });
      expect(plan.placeIds, ['2', '1']);
      expect(plan.path, hasLength(3));
      expect(plan.distanceKm, 1.25);
      expect(plan.walkingMinutes, 16);
      expect(plan.followsStreets, isTrue);
      expect(plan.methodLabel, contains('OSRM'));
      expect(plan.improvementPct, 1.5);
      expect(plan.visitMinutes, 120);
      expect(plan.totalMinutes, 136);
      expect(plan.costMad, 100);
      expect(plan.matches(['2', '1']), isTrue);
      expect(plan.matches(['1', '2']), isFalse);
    });

    test('repli Haversine signalé', () {
      final plan = ApiItineraryService.parse({
        'routing_provider': 'haversine',
        'stops': <Object>[],
        'geometry': <Object>[],
        'total_distance_m': 0,
        'total_travel_s': 0,
        'algorithm': <String, Object>{},
        'warnings': ['Service OSRM indisponible : distances estimées à vol d\'oiseau × 1,3'],
      });
      expect(plan.followsStreets, isFalse);
      expect(plan.warnings, hasLength(1));
    });

    test('erreur HTTP 404 (lieu inconnu) remontée en HttpStatusException', () async {
      final service = ApiItineraryService(
        _client(FakeHttpAdapter.json(404, {'detail': 'lieux introuvables ou inactifs : [9]'})),
      );
      expect(
        service.plan([
          PlaceJson.fromJson({...summaryJson, 'id': 9}),
        ]),
        throwsA(isA<HttpStatusException>()),
      );
    });
  });
}
