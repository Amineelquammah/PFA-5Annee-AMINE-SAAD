import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/data/local/marrakech_places.dart';
import 'package:marrakech_tourisme/data/models/place.dart';
import 'package:marrakech_tourisme/data/models/sourced_value.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';

void main() {
  test('les identifiants du catalogue sont uniques', () {
    final ids = marrakechPlaces.map((place) => place.id).toList();
    expect(ids.toSet().length, ids.length);
  });

  test('le catalogue hors ligne couvre les six catégories principales', () {
    // Hammams, places et sites religieux n'existent que dans le catalogue réel (API).
    const offline = {
      PlaceCategory.monument,
      PlaceCategory.museum,
      PlaceCategory.garden,
      PlaceCategory.souk,
      PlaceCategory.restaurant,
      PlaceCategory.cafe,
    };
    for (final category in offline) {
      expect(marrakechPlaces.where((place) => place.category == category), isNotEmpty);
    }
  });

  test('tous les lieux sont situés dans l’agglomération de Marrakech', () {
    for (final place in marrakechPlaces) {
      expect(place.location.latitude, inInclusiveRange(31.55, 31.72), reason: place.id);
      expect(place.location.longitude, inInclusiveRange(-8.12, -7.90), reason: place.id);
    }
  });

  test('la durée de visite n’est jamais présentée comme une donnée OSM', () {
    for (final place in marrakechPlaces) {
      expect(place.visitDuration?.origin, isNot(ValueOrigin.osm), reason: place.id);
    }
  });

  test('aucune valeur de démonstration n’est présentée comme réelle (OSM ou vérifiée)', () {
    for (final place in marrakechPlaces) {
      expect(place.cost?.isFactual ?? false, isFalse, reason: place.id);
      expect(place.visitDuration?.isFactual ?? false, isFalse, reason: place.id);
      expect(place.openingHours?.origin, anyOf(isNull, ValueOrigin.assumed), reason: place.id);
    }
  });

  test('le catalogue contient des informations manquantes et des horaires supposés', () {
    expect(marrakechPlaces.where((place) => place.description == null), isNotEmpty);
    expect(marrakechPlaces.where((place) => place.address == null), isNotEmpty);
    expect(marrakechPlaces.where((place) => place.openingHours == null), isNotEmpty);
    expect(marrakechPlaces.where((place) => place.openingHours?.isAssumed ?? false), isNotEmpty);
  });

  test('le dépôt local renvoie le catalogue', () async {
    final places = await const LocalPlaceRepository().fetchPlaces();
    expect(places, hasLength(marrakechPlaces.length));
  });
}
