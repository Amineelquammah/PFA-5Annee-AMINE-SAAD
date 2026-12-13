/// État global renvoyé par `GET /health` (schéma `HealthResponse` du backend).
enum ServiceStatus { ok, degraded }

/// État d'une dépendance du backend (base de données…).
class ComponentHealth {
  const ComponentHealth({required this.ok, this.detail});

  /// Construit depuis le JSON ; lève [FormatException] si le format est invalide.
  factory ComponentHealth.fromJson(Object? json) {
    if (json is! Map<String, dynamic>) {
      throw const FormatException('Composant : objet attendu');
    }
    final status = json['status'];
    final detail = json['detail'];
    if (status != 'ok' && status != 'error') {
      throw FormatException('Composant : statut inconnu « $status »');
    }
    if (detail != null && detail is! String) {
      throw const FormatException('Composant : détail texte attendu');
    }
    return ComponentHealth(ok: status == 'ok', detail: detail as String?);
  }

  final bool ok;
  final String? detail;
}

/// Réponse complète de `GET /health`.
class HealthStatus {
  const HealthStatus({
    required this.status,
    required this.version,
    required this.environment,
    required this.checks,
  });

  /// Construit depuis le JSON ; lève [FormatException] si le format est invalide.
  factory HealthStatus.fromJson(Map<String, dynamic> json) {
    final status = switch (json['status']) {
      'ok' => ServiceStatus.ok,
      'degraded' => ServiceStatus.degraded,
      final other => throw FormatException('Statut global inconnu « $other »'),
    };
    final version = json['version'];
    final environment = json['environment'];
    final checks = json['checks'];
    if (version is! String || environment is! String) {
      throw const FormatException('Version et environnement texte attendus');
    }
    if (checks is! Map<String, dynamic>) {
      throw const FormatException('Liste des vérifications attendue');
    }
    return HealthStatus(
      status: status,
      version: version,
      environment: environment,
      checks: {
        for (final MapEntry(:key, :value) in checks.entries) key: ComponentHealth.fromJson(value),
      },
    );
  }

  final ServiceStatus status;
  final String version;
  final String environment;
  final Map<String, ComponentHealth> checks;

  /// Vrai seulement si le backend et toutes ses dépendances sont opérationnels.
  bool get isAvailable => status == ServiceStatus.ok && checks.values.every((check) => check.ok);

  /// Noms des dépendances en erreur.
  List<String> get failingComponents => [
    for (final MapEntry(:key, :value) in checks.entries)
      if (!value.ok) key,
  ];
}
