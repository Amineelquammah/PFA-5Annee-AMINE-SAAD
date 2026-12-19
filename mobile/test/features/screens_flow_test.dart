import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/routes.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/features/explore/explore_screen.dart';
import 'package:marrakech_tourisme/features/itinerary/itinerary_screen.dart';
import 'package:marrakech_tourisme/features/place_details/place_details_screen.dart';
import 'package:marrakech_tourisme/features/recommendations/recommendations_screen.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers/pump_app.dart';

/// Écran de téléphone (360 × 780 dp), proche de l'émulateur utilisé.
void _phone(WidgetTester tester) {
  tester.view
    ..physicalSize = const Size(1080, 2340)
    ..devicePixelRatio = 3;
  addTearDown(tester.view.reset);
}

/// Fait défiler la page jusqu'à [finder] et le centre à l'écran (hors de la
/// barre de navigation).
Future<void> _scrollTo(WidgetTester tester, Finder finder) async {
  await tester.scrollUntilVisible(finder, 200, scrollable: find.byType(Scrollable).first);
  await Scrollable.ensureVisible(tester.element(finder), alignment: 0.5);
  await tester.pumpAndSettle();
}

Finder _tab(String label) =>
    find.descendant(of: find.byType(NavigationBar), matching: find.text(label));

void main() {
  testWidgets('accueil : en-tête, bannière, catégories et lieux populaires', (tester) async {
    _phone(tester);
    await pumpApp(tester);

    expect(find.text(AppStrings.homeLocation), findsOneWidget);
    expect(find.text(AppStrings.homeWelcome), findsOneWidget);
    expect(find.byKey(const Key('home-search')), findsOneWidget);
    expect(find.text(AppStrings.homeBannerTitle), findsOneWidget);
    await _scrollTo(tester, find.byKey(const Key('home-category-monument')));
    expect(find.text('Monuments'), findsOneWidget);
    await _scrollTo(tester, find.byKey(const Key('popular-places')));
    expect(find.text('Mosquée de la Koutoubia'), findsOneWidget);
  });

  testWidgets('une catégorie de l’accueil ouvre Explorer filtré', (tester) async {
    _phone(tester);
    await pumpApp(tester);

    const garden = Key('home-category-garden');
    await _scrollTo(tester, find.byKey(garden));
    await tester.tap(find.byKey(garden));
    await tester.pumpAndSettle();

    expect(find.byType(ExploreScreen), findsOneWidget);
    final chip = tester.widget<FilterChip>(find.widgetWithText(FilterChip, 'Jardins'));
    expect(chip.selected, isTrue);
  });

  testWidgets('recherche depuis l’accueil, liste puis fiche du lieu', (tester) async {
    _phone(tester);
    await pumpApp(tester);

    await tester.enterText(find.byKey(const Key('home-search')), 'majorelle');
    await tester.testTextInput.receiveAction(TextInputAction.search);
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('explore-list')), findsOneWidget);
    expect(find.text('Jardin Majorelle'), findsOneWidget);

    await tester.tap(find.text('Jardin Majorelle'));
    await tester.pumpAndSettle();
    expect(find.byType(PlaceDetailsScreen), findsOneWidget);
  });

  testWidgets('Explorer : carte, marqueur, aperçu puis fiche', (tester) async {
    _phone(tester);
    await pumpApp(tester, location: AppRoutes.explore);

    expect(find.byKey(const Key('explore-map')), findsOneWidget);
    expect(find.byKey(const Key('demo-data-chip')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('marker-jardins-menara')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('map-preview')), findsOneWidget);

    await tester.tap(find.byTooltip(AppStrings.openPlace));
    await tester.pumpAndSettle();
    final details = tester.widget<PlaceDetailsScreen>(find.byType(PlaceDetailsScreen));
    expect(details.placeId, 'jardins-menara');
  });

  testWidgets('Explorer : recherche sans résultat puis réinitialisation', (tester) async {
    _phone(tester);
    await pumpApp(tester, location: AppRoutes.explore);

    await tester.enterText(find.byKey(const Key('explore-search')), 'zzzz');
    await tester.pumpAndSettle();
    expect(find.text(AppStrings.noResults), findsOneWidget);

    await tester.tap(find.text(AppStrings.resetFilters));
    await tester.pumpAndSettle();
    expect(find.text(AppStrings.noResults), findsNothing);
  });

  testWidgets('fiche : estimations, informations manquantes et ajout à l’itinéraire', (
    tester,
  ) async {
    _phone(tester);
    // Le Cyber Parc n'a pas de description dans le catalogue.
    await pumpApp(tester, location: AppRoutes.placeDetails('cyber-parc'));

    expect(find.text('Cyber Parc Arsat Moulay Abdeslam'), findsOneWidget);
    expect(find.text(AppStrings.noDescription), findsOneWidget);

    await tester.tap(find.byKey(const Key('add-to-itinerary')));
    await tester.pumpAndSettle();
    expect(find.text(AppStrings.addedToItinerary), findsOneWidget);
    expect(find.byKey(const Key('remove-from-itinerary')), findsOneWidget);

    await tester.tap(_tab(AppStrings.itineraryTab));
    await tester.pumpAndSettle();
    expect(find.byType(ItineraryScreen), findsOneWidget);
    expect(find.byKey(const Key('itinerary-summary')), findsOneWidget);
  });

  testWidgets('fiche : horaires supposés présentés comme une hypothèse', (tester) async {
    _phone(tester);
    await pumpApp(tester, location: AppRoutes.placeDetails('palais-badi'));
    await _scrollTo(tester, find.textContaining(AppStrings.assumedHoursNote));

    expect(find.text('Hypothèse : 9 h – 18 h'), findsOneWidget);
    expect(find.textContaining(AppStrings.assumedHoursNote), findsOneWidget);
  });

  testWidgets('fiche d’un lieu inconnu : état explicite et retour', (tester) async {
    _phone(tester);
    await pumpApp(tester, location: AppRoutes.placeDetails('inexistant'));

    expect(find.text(AppStrings.placeNotFound), findsOneWidget);
    await tester.tap(find.text(AppStrings.backToExplore));
    await tester.pumpAndSettle();
    expect(find.byType(ExploreScreen), findsOneWidget);
  });

  testWidgets('itinéraire vide : actions vers Explorer et recommandations', (tester) async {
    _phone(tester);
    await pumpApp(tester, location: AppRoutes.itinerary);

    expect(find.byKey(const Key('itinerary-empty')), findsOneWidget);
    await tester.tap(find.text(AppStrings.recommendationsAction));
    await tester.pumpAndSettle();
    expect(find.byType(RecommendationsScreen), findsOneWidget);
  });

  testWidgets('recommandations simulées, ajout à l’itinéraire et recalcul', (tester) async {
    _phone(tester);
    await pumpApp(tester, location: AppRoutes.recommendations);

    expect(find.text(AppStrings.simulatedNotice), findsOneWidget);
    await _scrollTo(tester, find.byKey(const Key('generate-recommendations')));
    await tester.tap(find.byKey(const Key('generate-recommendations')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('recommendation-results')), findsOneWidget);

    await _scrollTo(tester, find.byKey(const Key('add-all-recommendations')));
    await tester.tap(find.byKey(const Key('add-all-recommendations')));
    await tester.pumpAndSettle();

    await tester.tap(_tab(AppStrings.itineraryTab));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('itinerary-map')), findsOneWidget);
    expect(find.byKey(const Key('itinerary-summary')), findsOneWidget);

    final recalc = find.byKey(const Key('recalculate-order'));
    expect(tester.widget<FilledButton>(recalc).onPressed, isNotNull);
    await tester.tap(recalc);
    await tester.pumpAndSettle();
    expect(find.byType(SnackBar), findsOneWidget);
  });

  testWidgets('un budget nul sans lieu gratuit dans la catégorie : état vide', (tester) async {
    _phone(tester);
    await pumpApp(tester, location: AppRoutes.recommendations);

    await _scrollTo(tester, find.byKey(const ValueKey('pref-museum')));
    await tester.tap(find.byKey(const ValueKey('pref-museum')));
    await tester.pump();
    final budget = find.byType(Slider).first;
    await _scrollTo(tester, budget);
    await tester.drag(budget, const Offset(-600, 0));
    await tester.pumpAndSettle();

    await _scrollTo(tester, find.byKey(const Key('generate-recommendations')));
    await tester.tap(find.byKey(const Key('generate-recommendations')));
    await tester.pumpAndSettle();
    await _scrollTo(tester, find.byKey(const Key('no-recommendations')));
    expect(find.byKey(const Key('no-recommendations')), findsOneWidget);
  });
}
