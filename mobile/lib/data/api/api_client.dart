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
  Future<JsonResponse> getJson(String path, {Set<int> acceptedStatusCodes = const {200}}) async {
    final Response<Object?> response;
    try {
      response = await _dio.get<Object?>(
        path,
        options: Options(
          responseType: ResponseType.json,
          validateStatus: (status) => status != null && acceptedStatusCodes.contains(status),
        ),
      );
    } on DioException catch (error) {
      throw _toApiException(error);
    }

    final body = response.data;
    if (body is! Map<String, dynamic>) {
      throw InvalidResponseException('Objet JSON attendu pour $path');
    }
    return JsonResponse(response.statusCode!, body);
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
