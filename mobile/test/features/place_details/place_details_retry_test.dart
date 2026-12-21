import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/routes.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/data/api/api_exception.dart';
import 'package:marrakech_tourisme/data/local/marrakech_places.dart';
import 'package:marrakech_tourisme/data/models/place.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';

import '../../helpers/pump_app.dart';

/// Échoue au premier chargement du détail, puis répond normalement.
class _FlakyDetailRepository extends LocalPlaceRepository {
  _FlakyDetailRepository();

  int detailCalls = 0;

  @override
  Future<Place?> fetchPlace(String id) async {
    detailCalls++;
    if (detailCalls == 1) throw const NetworkException('serveur injoignable');
    return super.fetchPlace(id);
  }
}

void main() {
  testWidgets('« Réessayer » recharge le détail du lieu après une erreur réseau', (tester) async {
    final repository = _FlakyDetailRepository();
    final place = marrakechPlaces.first;
    await pumpApp(tester, location: AppRoutes.placeDetails(place.id), placeRepository: repository);

    expect(find.text(AppStrings.placesError), findsOneWidget);
    expect(repository.detailCalls, 1);

    await tester.tap(find.text(AppStrings.retry));
    await tester.pumpAndSettle();

    expect(repository.detailCalls, 2);
    expect(find.text(AppStrings.placesError), findsNothing);
    expect(find.text(place.name), findsWidgets);
  });
}
