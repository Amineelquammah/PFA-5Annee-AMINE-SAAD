import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:marrakech_tourisme/data/models/health_status.dart';
import 'package:marrakech_tourisme/data/repositories/health_repository.dart';

/// Réponse `/health` réelle du backend quand tout fonctionne.
const healthyJson = {
  'status': 'ok',
  'version': '0.1.0',
  'environment': 'dev',
  'checks': {
    'database': {'status': 'ok', 'detail': 'PostGIS 3.4.3'},
  },
};

/// Réponse `/health` du backend quand la base est en erreur (HTTP 503).
const degradedJson = {
  'status': 'degraded',
  'version': '0.1.0',
  'environment': 'dev',
  'checks': {
    'database': {'status': 'error', 'detail': 'connexion refusée'},
  },
};

final healthyStatus = HealthStatus.fromJson(healthyJson);
final degradedStatus = HealthStatus.fromJson(degradedJson);

/// Corps de réponse JSON ([body] encodé, ou tel quel si c'est une chaîne).
ResponseBody jsonBody(int statusCode, Object? body) => ResponseBody.fromString(
  body is String ? body : jsonEncode(body),
  statusCode,
  headers: {
    Headers.contentTypeHeader: [Headers.jsonContentType],
  },
);

/// Adaptateur HTTP de test pour Dio : aucune requête réseau réelle.
class FakeHttpAdapter implements HttpClientAdapter {
  FakeHttpAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;
  final requests = <RequestOptions>[];

  /// Répond avec [body] encodé en JSON (ou tel quel si c'est une chaîne).
  factory FakeHttpAdapter.json(int statusCode, Object? body) =>
      FakeHttpAdapter((_) async => jsonBody(statusCode, body));

  /// Échoue comme Dio le ferait pour une erreur de type [type].
  factory FakeHttpAdapter.failing(DioExceptionType type) =>
      FakeHttpAdapter((options) async => throw DioException(requestOptions: options, type: type));

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) {
    requests.add(options);
    return _handler(options);
  }

  @override
  void close({bool force = false}) {}
}

/// Dépôt `/health` de test, piloté par une fonction.
class FakeHealthRepository implements HealthRepository {
  FakeHealthRepository(this._fetch);

  /// Renvoie toujours un backend opérationnel.
  FakeHealthRepository.healthy() : _fetch = (() async => healthyStatus);

  Future<HealthStatus> Function() _fetch;
  int calls = 0;

  /// Change la réponse des appels suivants.
  set onFetch(Future<HealthStatus> Function() fetch) => _fetch = fetch;

  @override
  Future<HealthStatus> fetchHealth() {
    calls++;
    return _fetch();
  }
}
