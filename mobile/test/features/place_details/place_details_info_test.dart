import 'dart:ui';

import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/routes.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/core/constants/cuisine_labels.dart';
import 'package:marrakech_tourisme/data/models/place.dart';
import 'package:marrakech_tourisme/data/models/sourced_value.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';

import '../../helpers/pump_app.dart';

class _SinglePlaceRepository extends LocalPlaceRepository {
  const _SinglePlaceRepository(this.place);

  final Place place;

  @override
  Future<Place?> fetchPlace(String id) async => place;
}

Future<void> _open(
  WidgetTester tester, {
  String? website,
  String? phone,
  String? cuisine,
  SourcedValue<int>? cost,
  CostStatus? costStatus,
}) async {
  // Écran assez haut pour que toute la fiche, construite à la demande, existe.
  tester.view.physicalSize = const Size(360, 2000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await pumpApp(
    tester,
    location: AppRoutes.placeDetails('1'),
    placeRepository: _SinglePlaceRepository(
      Place(
        id: '1',
        name: 'Lieu de test',
        category: PlaceCategory.restaurant,
        location: const GeoPoint(31.63, -7.99),
        website: website,
        phone: phone,
        cuisine: cuisine,
        cost: cost,
        costStatus: costStatus,
      ),
    ),
  );
}

void main() {
  testWidgets('affiche la cuisine, le téléphone et le site quand ils existent', (tester) async {
    await _open(
      tester,
      website: 'https://example.org',
      phone: '+212 524 000 001;+212 700 000 002',
      cuisine: 'moroccan;ice_cream',
    );

    expect(find.text(AppStrings.cuisine), findsOneWidget);
    expect(find.text('Marocaine, glaces'), findsOneWidget);
    expect(find.text(AppStrings.phone), findsOneWidget);
    expect(find.text('+212 524 000 001\n+212 700 000 002'), findsOneWidget);
    expect(find.text(AppStrings.website), findsOneWidget);
    expect(find.text('https://example.org'), findsOneWidget);
  });

  testWidgets('sans ces données : aucune ligne vide, adresse signalée manquante', (tester) async {
    await _open(tester);

    expect(find.text(AppStrings.noAddress), findsOneWidget);
    expect(find.text(AppStrings.cuisine), findsNothing);
    expect(find.text(AppStrings.phone), findsNothing);
    expect(find.text(AppStrings.website), findsNothing);
  });

  const estimated = SourcedValue(150, ValueOrigin.estimated, basis: 'défaut de la catégorie');
  const free = SourcedValue(0, ValueOrigin.osm, basis: 'tag fee=no');
  const paid = SourcedValue(100, ValueOrigin.osm, basis: 'tag charge=Dh 100');
  for (final (status, cost, text) in [
    (CostStatus.free, free, 'Gratuit'),
    (CostStatus.paid, paid, '100 MAD'),
    (CostStatus.paidUnknown, null, 'Payant — tarif non renseigné'),
    (CostStatus.estimated, estimated, 'Tarif estimé : ≈ 150 MAD'),
    (CostStatus.unknown, null, 'Tarif non renseigné'),
  ]) {
    testWidgets('tarif ${status.code} : « $text »', (tester) async {
      await _open(tester, cost: cost, costStatus: status);

      expect(find.text(AppStrings.price), findsOneWidget);
      expect(find.text(text), findsOneWidget);
      expect(
        find.textContaining('Gratuit'),
        status == CostStatus.free ? findsOneWidget : findsNothing,
      );
      expect(
        find.text(AppStrings.paidUnknownNote),
        status == CostStatus.paidUnknown ? findsOneWidget : findsNothing,
      );
    });
  }

  test('cuisine : doublons regroupés, valeur inconnue conservée', () {
    expect(CuisineLabels.format('moroccan;maroccan'), 'Marocaine');
    expect(CuisineLabels.format('street_food; pizza'), 'Street food, pizza');
  });
}
