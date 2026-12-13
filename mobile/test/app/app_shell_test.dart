import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/routes.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/features/explore/explore_screen.dart';
import 'package:marrakech_tourisme/features/home/home_screen.dart';
import 'package:marrakech_tourisme/features/itinerary/itinerary_screen.dart';
import 'package:marrakech_tourisme/features/map/map_screen.dart';
import 'package:marrakech_tourisme/features/place_details/place_details_screen.dart';
import 'package:marrakech_tourisme/features/recommendations/recommendations_screen.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers/pump_app.dart';

Finder _tab(String label) =>
    find.descendant(of: find.byType(NavigationBar), matching: find.text(label));

int _selectedIndex(WidgetTester tester) =>
    tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex;

void main() {
  testWidgets('la barre de navigation propose les 5 onglets', (tester) async {
    await pumpApp(tester);

    for (final label in [
      AppStrings.homeTab,
      AppStrings.exploreTab,
      AppStrings.recommendationsTab,
      AppStrings.itineraryTab,
      AppStrings.mapTab,
    ]) {
      expect(_tab(label), findsOneWidget);
    }
    expect(_selectedIndex(tester), 0);
  });

  testWidgets('un appui sur chaque onglet affiche son écran', (tester) async {
    await pumpApp(tester);

    final tabs = <(String, Type)>[
      (AppStrings.exploreTab, ExploreScreen),
      (AppStrings.recommendationsTab, RecommendationsScreen),
      (AppStrings.itineraryTab, ItineraryScreen),
      (AppStrings.mapTab, MapScreen),
      (AppStrings.homeTab, HomeScreen),
    ];
    for (final (label, screen) in tabs) {
      await tester.tap(_tab(label));
      await tester.pumpAndSettle();
      expect(find.byType(screen), findsOneWidget, reason: label);
    }
    expect(_selectedIndex(tester), 0);
  });

  testWidgets("chaque onglet garde sa pile et un nouvel appui revient à sa racine", (tester) async {
    final router = await pumpApp(tester, location: AppRoutes.explore);
    router.go(AppRoutes.placeDetails('42'));
    await tester.pumpAndSettle();
    expect(find.byType(PlaceDetailsScreen), findsOneWidget);

    // Changer d'onglet puis revenir : le détail du lieu est conservé.
    await tester.tap(_tab(AppStrings.mapTab));
    await tester.pumpAndSettle();
    expect(find.byType(MapScreen), findsOneWidget);
    await tester.tap(_tab(AppStrings.exploreTab));
    await tester.pumpAndSettle();
    expect(find.byType(PlaceDetailsScreen), findsOneWidget);
    expect(_selectedIndex(tester), 1);

    // Nouvel appui sur l'onglet actif : retour à la liste.
    await tester.tap(_tab(AppStrings.exploreTab));
    await tester.pumpAndSettle();
    expect(find.byType(ExploreScreen), findsOneWidget);
    expect(find.byType(PlaceDetailsScreen), findsNothing);
  });
}
