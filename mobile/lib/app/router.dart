import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../features/explore/explore_screen.dart';
import '../features/home/home_screen.dart';
import '../features/itinerary/itinerary_screen.dart';
import '../features/map/map_screen.dart';
import '../features/place_details/place_details_screen.dart';
import '../features/preferences/preferences_screen.dart';
import '../features/recommendations/recommendations_screen.dart';
import 'app_shell.dart';
import 'not_found_screen.dart';
import 'routes.dart';

/// Routeur de l'application, partagé via Riverpod.
final routerProvider = Provider<GoRouter>((ref) {
  final router = createRouter();
  ref.onDispose(router.dispose);
  return router;
});

/// Construit le routeur.
///
/// Les cinq onglets principaux sont des branches d'un [StatefulShellRoute] :
/// chaque onglet garde sa propre pile de navigation. Les préférences
/// s'ouvrent en plein écran, au-dessus de la barre de navigation.
GoRouter createRouter({String initialLocation = AppRoutes.home}) {
  final rootNavigatorKey = GlobalKey<NavigatorState>();

  return GoRouter(
    navigatorKey: rootNavigatorKey,
    initialLocation: initialLocation,
    errorBuilder: (context, state) => NotFoundScreen(location: state.uri.toString()),
    routes: [
      StatefulShellRoute.indexedStack(
        builder: (context, state, navigationShell) => AppShell(navigationShell: navigationShell),
        branches: [
          StatefulShellBranch(
            routes: [
              GoRoute(path: AppRoutes.home, builder: (context, state) => const HomeScreen()),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: AppRoutes.explore,
                builder: (context, state) => const ExploreScreen(),
                routes: [
                  GoRoute(
                    path: 'places/:${AppRoutes.placeIdParam}',
                    builder: (context, state) =>
                        PlaceDetailsScreen(placeId: state.pathParameters[AppRoutes.placeIdParam]!),
                  ),
                ],
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: AppRoutes.recommendations,
                builder: (context, state) => const RecommendationsScreen(),
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [
              GoRoute(
                path: AppRoutes.itinerary,
                builder: (context, state) => const ItineraryScreen(),
              ),
            ],
          ),
          StatefulShellBranch(
            routes: [GoRoute(path: AppRoutes.map, builder: (context, state) => const MapScreen())],
          ),
        ],
      ),
      GoRoute(
        path: AppRoutes.preferences,
        parentNavigatorKey: rootNavigatorKey,
        builder: (context, state) => const PreferencesScreen(),
      ),
    ],
  );
}
