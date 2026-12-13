import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../data/models/health_status.dart';
import '../../data/repositories/health_repository.dart';

/// État de l'API affiché sur l'accueil.
///
/// Pas de nouvelle tentative automatique : l'utilisateur relance la
/// vérification lui-même (`ref.invalidate(apiHealthProvider)`).
final apiHealthProvider = FutureProvider.autoDispose<HealthStatus>(
  (ref) => ref.watch(healthRepositoryProvider).fetchHealth(),
  retry: (retryCount, error) => null,
);
