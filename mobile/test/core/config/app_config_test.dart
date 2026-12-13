import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/core/config/app_config.dart';

void main() {
  test("l'URL par défaut vise l'hôte vu depuis l'émulateur Android", () {
    expect(AppConfig.defaultApiBaseUrl, 'http://10.0.2.2:8001');
    expect(AppConfig.fromEnvironment().apiBaseUrl, Uri.parse('http://10.0.2.2:8001'));
  });

  test('le HTTP vers 10.0.2.2 est accepté hors build release', () {
    final config = AppConfig.fromValues(apiBaseUrl: 'http://10.0.2.2:8001', isRelease: false);
    expect(config.apiBaseUrl.host, '10.0.2.2');
  });

  for (final host in ['192.168.1.20', 'localhost', '127.0.0.1', 'api.example.org', '10.0.2.20']) {
    test('le HTTP vers un autre hôte est refusé, même hors release : $host', () {
      expect(
        () => AppConfig.fromValues(apiBaseUrl: 'http://$host:8001', isRelease: false),
        throwsArgumentError,
      );
    });
  }

  test('le HTTPS est accepté hors build release, quel que soit l’hôte', () {
    final config = AppConfig.fromValues(apiBaseUrl: 'https://192.168.1.20', isRelease: false);
    expect(config.apiBaseUrl.scheme, 'https');
  });

  test('les hôtes HTTP autorisés se limitent à 10.0.2.2', () {
    expect(AppConfig.cleartextHosts, {'10.0.2.2'});
  });

  test('le HTTP est refusé en build release', () {
    expect(
      () => AppConfig.fromValues(apiBaseUrl: 'http://10.0.2.2:8001', isRelease: true),
      throwsArgumentError,
    );
  });

  test('le HTTPS est accepté en build release', () {
    final config = AppConfig.fromValues(apiBaseUrl: 'https://api.example.org', isRelease: true);
    expect(config.apiBaseUrl.scheme, 'https');
  });

  for (final invalid in ['', 'localhost:8001', 'ftp://10.0.2.2', '/health']) {
    test('une URL invalide est refusée : « $invalid »', () {
      expect(
        () => AppConfig.fromValues(apiBaseUrl: invalid, isRelease: false),
        throwsArgumentError,
      );
    });
  }
}
