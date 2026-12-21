import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:marrakech_tourisme/app/app.dart';
import 'package:marrakech_tourisme/app/router.dart';
import 'package:marrakech_tourisme/app/routes.dart';
import 'package:marrakech_tourisme/data/repositories/health_repository.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';
import 'package:marrakech_tourisme/data/services/itinerary_service.dart';
import 'package:marrakech_tourisme/data/services/recommendation_service.dart';
import 'package:marrakech_tourisme/features/map/widgets/marrakech_map.dart';

import 'fakes.dart';

/// Lance l'application complète à l'adresse [location] et renvoie son routeur.
///
/// Le dépôt `/health` est remplacé par [healthRepository] (backend opérationnel
/// par défaut), le catalogue, les recommandations et les itinéraires par leurs
/// versions locales, et les tuiles de carte sont désactivées : aucun test ne
/// fait d'appel réseau.
Future<GoRouter> pumpApp(
  WidgetTester tester, {
  String location = AppRoutes.home,
  HealthRepository? healthRepository,
  PlaceRepository? placeRepository,
  List<Override> overrides = const [],
}) async {
  final router = createRouter(initialLocation: location);
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        routerProvider.overrideWith((ref) => router),
        mapTilesEnabledProvider.overrideWith((ref) => false),
        placeRepositoryProvider.overrideWith(
          (ref) => placeRepository ?? const LocalPlaceRepository(),
        ),
        recommendationServiceProvider.overrideWith(
          (ref) => LocalRecommendationService(ref.watch(placeRepositoryProvider)),
        ),
        itineraryServiceProvider.overrideWith((ref) => const LocalItineraryService()),
        ...overrides,
        healthRepositoryProvider.overrideWith(
          (ref) => healthRepository ?? FakeHealthRepository.healthy(),
        ),
      ],
      child: const MarrakechTourismeApp(),
    ),
  );
  await tester.pumpAndSettle();
  return router;
}
