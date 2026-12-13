import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/data/api/api_client.dart';
import 'package:marrakech_tourisme/data/api/api_exception.dart';
import 'package:marrakech_tourisme/data/models/health_status.dart';
import 'package:marrakech_tourisme/data/repositories/health_repository.dart';

import '../../helpers/fakes.dart';

HealthRepository _repository(FakeHttpAdapter adapter) => HealthRepository(
  ApiClient(Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = adapter),
);

void main() {
  test('HTTP 200 « ok » : backend disponible', () async {
    final adapter = FakeHttpAdapter.json(200, healthyJson);

    final health = await _repository(adapter).fetchHealth();

    expect(health.isAvailable, isTrue);
    expect(adapter.requests.single.path, '/health');
    expect(adapter.requests.single.method, 'GET');
  });

  test('HTTP 503 « degraded » : réponse lue, backend non disponible', () async {
    final health = await _repository(FakeHttpAdapter.json(503, degradedJson)).fetchHealth();

    expect(health.status, ServiceStatus.degraded);
    expect(health.isAvailable, isFalse);
  });

  test('erreur HTTP (500) : HttpStatusException', () async {
    await expectLater(
      _repository(FakeHttpAdapter.json(500, {'detail': 'Internal Server Error'})).fetchHealth(),
      throwsA(isA<HttpStatusException>().having((e) => e.statusCode, 'statusCode', 500)),
    );
  });

  test('serveur inaccessible : NetworkException', () async {
    await expectLater(
      _repository(FakeHttpAdapter.failing(DioExceptionType.connectionError)).fetchHealth(),
      throwsA(isA<NetworkException>()),
    );
  });

  test('HTTP 200 avec un format invalide : InvalidResponseException', () async {
    await expectLater(
      _repository(FakeHttpAdapter.json(200, {'status': 'ok'})).fetchHealth(),
      throwsA(isA<InvalidResponseException>()),
    );
  });

  test('HTTP 200 annonçant « degraded » : réponse incohérente refusée', () async {
    await expectLater(
      _repository(FakeHttpAdapter.json(200, degradedJson)).fetchHealth(),
      throwsA(isA<InvalidResponseException>()),
    );
  });

  test('HTTP 503 annonçant « ok » : réponse incohérente refusée', () async {
    await expectLater(
      _repository(FakeHttpAdapter.json(503, healthyJson)).fetchHealth(),
      throwsA(isA<InvalidResponseException>()),
    );
  });
}
