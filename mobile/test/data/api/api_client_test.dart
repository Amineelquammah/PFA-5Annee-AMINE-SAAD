import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/data/api/api_client.dart';
import 'package:marrakech_tourisme/data/api/api_exception.dart';

import '../../helpers/fakes.dart';

ApiClient _client(FakeHttpAdapter adapter) =>
    ApiClient(Dio(BaseOptions(baseUrl: 'http://api.test'))..httpClientAdapter = adapter);

void main() {
  group('ApiClient.getJson', () {
    test('renvoie le code et le corps JSON d’une réponse valide', () async {
      final adapter = FakeHttpAdapter.json(200, healthyJson);

      final response = await _client(adapter).getJson('/health');

      expect(response.statusCode, 200);
      expect(response.body['status'], 'ok');
      expect(adapter.requests.single.uri.toString(), 'http://api.test/health');
    });

    test('accepte un code listé dans acceptedStatusCodes', () async {
      final response = await _client(FakeHttpAdapter.json(503, degradedJson))
          .getJson('/health', acceptedStatusCodes: {200, 503});

      expect(response.statusCode, 503);
      expect(response.body['status'], 'degraded');
    });

    test('une erreur HTTP non acceptée lève HttpStatusException', () async {
      await expectLater(
        _client(FakeHttpAdapter.json(500, {'detail': 'boom'})).getJson('/health'),
        throwsA(isA<HttpStatusException>().having((e) => e.statusCode, 'statusCode', 500)),
      );
    });

    test('un 503 non accepté lève HttpStatusException', () async {
      await expectLater(
        _client(FakeHttpAdapter.json(503, degradedJson)).getJson('/health'),
        throwsA(isA<HttpStatusException>().having((e) => e.statusCode, 'statusCode', 503)),
      );
    });

    for (final type in [
      DioExceptionType.connectionError,
      DioExceptionType.connectionTimeout,
      DioExceptionType.receiveTimeout,
      DioExceptionType.sendTimeout,
    ]) {
      test('serveur inaccessible ($type) : NetworkException', () async {
        await expectLater(
          _client(FakeHttpAdapter.failing(type)).getJson('/health'),
          throwsA(isA<NetworkException>()),
        );
      });
    }

    test('un corps JSON illisible lève InvalidResponseException', () async {
      await expectLater(
        _client(FakeHttpAdapter.json(200, '{pas du json')).getJson('/health'),
        throwsA(isA<InvalidResponseException>()),
      );
    });

    test('un corps qui n’est pas un objet lève InvalidResponseException', () async {
      await expectLater(
        _client(FakeHttpAdapter.json(200, [1, 2])).getJson('/health'),
        throwsA(isA<InvalidResponseException>()),
      );
    });
  });

  test('Dio est configuré avec l’URL de AppConfig et des délais', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    final options = container.read(dioProvider).options;

    expect(options.baseUrl, 'http://10.0.2.2:8001');
    expect(options.connectTimeout, apiTimeout);
    expect(options.receiveTimeout, apiTimeout);
  });
}
