import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/data/models/health_status.dart';

import '../../helpers/fakes.dart';

Map<String, dynamic> _with(String key, Object? value) => {...healthyJson, key: value};

void main() {
  test('lit une réponse saine', () {
    final health = HealthStatus.fromJson(healthyJson);

    expect(health.status, ServiceStatus.ok);
    expect(health.version, '0.1.0');
    expect(health.environment, 'dev');
    expect(health.checks['database']!.ok, isTrue);
    expect(health.checks['database']!.detail, 'PostGIS 3.4.3');
    expect(health.isAvailable, isTrue);
    expect(health.failingComponents, isEmpty);
  });

  test('lit une réponse dégradée et liste les composants en erreur', () {
    final health = HealthStatus.fromJson(degradedJson);

    expect(health.status, ServiceStatus.degraded);
    expect(health.isAvailable, isFalse);
    expect(health.failingComponents, ['database']);
  });

  test("un statut « ok » avec un composant en erreur n'est pas disponible", () {
    final health = HealthStatus.fromJson(
      _with('checks', {
        'database': {'status': 'error'},
      }),
    );

    expect(health.isAvailable, isFalse);
  });

  final invalid = <String, Map<String, dynamic>>{
    'statut global inconnu': _with('status', 'up'),
    'statut global absent': {...healthyJson}..remove('status'),
    'version absente': {...healthyJson}..remove('version'),
    'environnement non texte': _with('environment', 3),
    'vérifications absentes': {...healthyJson}..remove('checks'),
    'vérifications en liste': _with('checks', []),
    'statut de composant inconnu': _with('checks', {
      'database': {'status': 'up'},
    }),
    'composant non objet': _with('checks', {'database': 'ok'}),
    'détail non texte': _with('checks', {
      'database': {'status': 'ok', 'detail': 42},
    }),
  };
  for (final MapEntry(key: name, value: json) in invalid.entries) {
    test('refuse une réponse invalide : $name', () {
      expect(() => HealthStatus.fromJson(json), throwsFormatException);
    });
  }
}
