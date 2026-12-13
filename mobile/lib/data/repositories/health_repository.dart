import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_client.dart';
import '../api/api_exception.dart';
import '../models/health_status.dart';

/// Accès à l'état du backend (`GET /health`).
class HealthRepository {
  HealthRepository(this._client);

  final ApiClient _client;

  /// Interroge `/health`.
  ///
  /// Le backend répond 200 si tout va bien et 503 (corps « degraded ») si une
  /// dépendance est en erreur. Toute réponse incohérente lève
  /// [InvalidResponseException] : l'API n'est jamais considérée comme
  /// disponible sans une réponse valide.
  Future<HealthStatus> fetchHealth() async {
    final response = await _client.getJson('/health', acceptedStatusCodes: const {200, 503});

    final HealthStatus health;
    try {
      health = HealthStatus.fromJson(response.body);
    } on FormatException catch (error) {
      throw InvalidResponseException('Réponse /health invalide : ${error.message}');
    }

    final expected = response.statusCode == 200 ? ServiceStatus.ok : ServiceStatus.degraded;
    if (health.status != expected) {
      throw InvalidResponseException(
        'Réponse /health incohérente : HTTP ${response.statusCode} avec le statut « ${health.status.name} »',
      );
    }
    return health;
  }
}

final healthRepositoryProvider = Provider<HealthRepository>(
  (ref) => HealthRepository(ref.watch(apiClientProvider)),
);
