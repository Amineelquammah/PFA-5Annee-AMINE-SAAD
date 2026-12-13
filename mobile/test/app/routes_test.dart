import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/routes.dart';

void main() {
  group('AppRoutes.placeDetails', () {
    test('construit le chemin du détail sous Explorer', () {
      expect(AppRoutes.placeDetails('42'), '/explore/places/42');
    });

    test('encode les identifiants OSM contenant une barre oblique', () {
      expect(
        AppRoutes.placeDetails('osm:node/519144892'),
        '/explore/places/osm%3Anode%2F519144892',
      );
    });
  });
}
