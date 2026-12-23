import 'dart:ui';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/routes.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/data/models/place.dart';
import 'package:marrakech_tourisme/data/models/sourced_value.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';
import 'package:marrakech_tourisme/features/itinerary/itinerary_providers.dart';
import 'package:marrakech_tourisme/features/itinerary/itinerary_screen.dart';

import '../../helpers/pump_app.dart';

Future<void> _open(WidgetTester tester, CostStatus status, {SourcedValue<int>? cost}) async {
  // Écran assez haut pour que la carte du lieu, sous le plan, soit construite.
  tester.view.physicalSize = const Size(400, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final place = Place(
    id: '1',
    name: 'Lieu de test',
    category: PlaceCategory.garden,
    location: const GeoPoint(31.64, -8),
    cost: cost,
    costStatus: status,
  );
  await pumpApp(
    tester,
    location: AppRoutes.itinerary,
    placeRepository: LocalPlaceRepository([place]),
  );
  ProviderScope.containerOf(tester.element(find.byType(ItineraryScreen)))
      .read(itineraryProvider.notifier)
      .add('1');
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('un lieu payant sans tarif ne rend pas l’itinéraire gratuit', (tester) async {
    await _open(tester, CostStatus.paidUnknown);

    expect(find.text('Gratuit'), findsNothing);
    expect(find.text(AppStrings.noPrice), findsOneWidget); // coût total
    expect(find.text(AppStrings.paidUnknownPrice), findsOneWidget); // carte du lieu
  });

  testWidgets('un itinéraire de lieux gratuits reste gratuit', (tester) async {
    await _open(tester, CostStatus.free, cost: const SourcedValue(0, ValueOrigin.osm));

    expect(find.text('Gratuit'), findsNWidgets(2)); // total et carte du lieu
  });
}
