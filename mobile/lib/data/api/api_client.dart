import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/config/app_config.dart';
import 'api_exception.dart';

/// Délai maximal pour établir la connexion puis pour recevoir la réponse.
const apiTimeout = Duration(seconds: 5);

/// Réponse JSON d'un appel réussi.
class JsonResponse {
  const JsonResponse(this.statusCode, this.body);

  final int statusCode;
  final Map<String, dynamic> body;
}

/// Client HTTP de l'API backend.
///
/// Toute erreur est convertie en [ApiException] : le reste de l'application
/// ne dépend pas de Dio.
class ApiClient {
  ApiClient(this._dio);

  final Dio _dio;

  /// Effectue `GET path` et renvoie le corps JSON (objet attendu).
  ///
  /// [acceptedStatusCodes] liste les codes considérés comme des réponses
  /// exploitables ; tout autre code lève [HttpStatusException].
  Future<JsonResponse> getJson(
    String path, {
    Set<int> acceptedStatusCodes = const {200},
    Map<String, Object?>? query,
    Duration? timeout,
  }) async {
    final body = await _send('GET', path, acceptedStatusCodes, query: query, timeout: timeout);
    if (body.data is! Map<String, dynamic>) {
      throw InvalidResponseException('Objet JSON attendu pour $path');
    }
    return JsonResponse(body.statusCode!, body.data as Map<String, dynamic>);
  }

  /// Effectue `GET path` et renvoie le corps JSON (liste attendue).
  Future<List<Object?>> getJsonList(String path, {Duration? timeout}) async {
    final body = await _send('GET', path, const {200}, timeout: timeout);
    if (body.data is! List) throw InvalidResponseException('Liste JSON attendue pour $path');
    return body.data as List<Object?>;
  }

  /// Effectue `POST path` avec [payload] en JSON et renvoie le corps JSON (objet attendu).
  Future<JsonResponse> postJson(
    String path,
    Map<String, Object?> payload, {
    Set<int> acceptedStatusCodes = const {200},
    Duration? timeout,
  }) async {
    final body = await _send('POST', path, acceptedStatusCodes, data: payload, timeout: timeout);
    if (body.data is! Map<String, dynamic>) {
      throw InvalidResponseException('Objet JSON attendu pour $path');
    }
    return JsonResponse(body.statusCode!, body.data as Map<String, dynamic>);
  }

  Future<Response<Object?>> _send(
    String method,
    String path,
    Set<int> acceptedStatusCodes, {
    Map<String, Object?>? query,
    Object? data,
    Duration? timeout,
  }) async {
    try {
      return await _dio.request<Object?>(
        path,
        data: data,
        queryParameters: query == null
            ? null
            : {
                for (final entry in query.entries)
                  if (entry.value != null) entry.key: entry.value,
              },
        options: Options(
          method: method,
          responseType: ResponseType.json,
          contentType: data == null ? null : Headers.jsonContentType,
          receiveTimeout: timeout,
          validateStatus: (status) => status != null && acceptedStatusCodes.contains(status),
        ),
      );
    } on DioException catch (error) {
      throw _toApiException(error);
    }
  }

  static ApiException _toApiException(DioException error) {
    switch (error.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.sendTimeout:
      case DioExceptionType.receiveTimeout:
        return const NetworkException('Délai de réponse dépassé');
      case DioExceptionType.connectionError:
        return const NetworkException('Serveur injoignable');
      case DioExceptionType.badResponse:
        final statusCode = error.response?.statusCode ?? 0;
        return HttpStatusException(statusCode, 'Code HTTP inattendu : $statusCode');
      case DioExceptionType.badCertificate:
        return const NetworkException('Certificat du serveur refusé');
      case DioExceptionType.cancel:
        return const NetworkException('Requête annulée');
      case DioExceptionType.transformTimeout:
      case DioExceptionType.unknown:
        // Corps illisible (JSON invalide) ou erreur réseau de bas niveau.
        return error.error is FormatException
            ? const InvalidResponseException('Réponse JSON illisible')
            : NetworkException('Erreur réseau : ${error.error ?? error.message}');
    }
  }
}

final dioProvider = Provider<Dio>((ref) {
  final config = ref.watch(appConfigProvider);
  final dio = Dio(
    BaseOptions(
      baseUrl: config.apiBaseUrl.toString(),
      connectTimeout: apiTimeout,
      receiveTimeout: apiTimeout,
      headers: {'Accept': 'application/json'},
    ),
  );
  ref.onDispose(dio.close);
  return dio;
});

final apiClientProvider = Provider<ApiClient>((ref) => ApiClient(ref.watch(dioProvider)));
