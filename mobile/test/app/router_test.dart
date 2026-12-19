import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/not_found_screen.dart';
import 'package:marrakech_tourisme/app/routes.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/features/explore/explore_screen.dart';
import 'package:marrakech_tourisme/features/home/home_screen.dart';
import 'package:marrakech_tourisme/features/itinerary/itinerary_screen.dart';
import 'package:marrakech_tourisme/features/map/map_screen.dart';
import 'package:marrakech_tourisme/features/place_details/place_details_screen.dart';
import 'package:marrakech_tourisme/features/preferences/preferences_screen.dart';
import 'package:marrakech_tourisme/features/recommendations/recommendations_screen.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers/pump_app.dart';

void main() {
  group('Routes des onglets', () {
    final cases = <String, (Type, String)>{
      AppRoutes.home: (HomeScreen, AppStrings.homeTitle),
      AppRoutes.explore: (ExploreScreen, AppStrings.exploreTitle),
      AppRoutes.recommendations: (RecommendationsScreen, AppStrings.recommendationsTitle),
      AppRoutes.itinerary: (ItineraryScreen, AppStrings.itineraryTitle),
      AppRoutes.map: (MapScreen, AppStrings.mapTitle),
    };

    for (final MapEntry(key: location, value: (screen, title)) in cases.entries) {
      testWidgets('$location affiche $screen avec la barre de navigation', (tester) async {
        await pumpApp(tester, location: location);

        expect(find.byType(screen), findsOneWidget);
        // L'accueil affiche son titre dans un en-tête, les autres onglets dans l'AppBar.
        expect(
          location == AppRoutes.home ? find.text(title) : find.widgetWithText(AppBar, title),
          findsOneWidget,
        );
        expect(find.byType(NavigationBar), findsOneWidget);
      });
    }
  });

  testWidgets("le détail d'un lieu reçoit l'identifiant décodé", (tester) async {
    await pumpApp(tester, location: AppRoutes.placeDetails('osm:node/519144892'));

    final screen = tester.widget<PlaceDetailsScreen>(find.byType(PlaceDetailsScreen));
    expect(screen.placeId, 'osm:node/519144892');
    expect(find.byType(NavigationBar), findsOneWidget);
  });

  testWidgets('les préférences s’ouvrent en plein écran et se referment', (tester) async {
    await pumpApp(tester);

    await tester.tap(find.byTooltip(AppStrings.homeSetPreferences));
    await tester.pumpAndSettle();
    expect(find.byType(PreferencesScreen), findsOneWidget);
    expect(find.byType(NavigationBar), findsNothing);

    await tester.tap(find.byType(BackButton));
    await tester.pumpAndSettle();
    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.byType(PreferencesScreen), findsNothing);
  });

  testWidgets('une adresse inconnue affiche la page introuvable', (tester) async {
    await pumpApp(tester, location: '/inexistant');

    expect(find.byType(NotFoundScreen), findsOneWidget);
    expect(find.text('/inexistant'), findsOneWidget);

    await tester.tap(find.text(AppStrings.backHome));
    await tester.pumpAndSettle();
    expect(find.byType(HomeScreen), findsOneWidget);
  });
}
