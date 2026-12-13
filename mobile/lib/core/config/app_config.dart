import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

/// Configuration de l'application selon l'environnement.
///
/// L'URL de l'API est définie **uniquement ici**. Elle se change au lancement :
/// `flutter run --dart-define=API_BASE_URL=https://api.example.org`.
class AppConfig {
  AppConfig._(this.apiBaseUrl);

  /// Adresse de l'API vue depuis l'émulateur Android (10.0.2.2 = machine hôte).
  static const defaultApiBaseUrl = 'http://10.0.2.2:8001';

  /// Hôtes joignables en HTTP non chiffré, et seulement hors build release.
  ///
  /// Doit rester identique à `android/app/src/debug/res/xml/network_security_config.xml`.
  /// Ce contrôle est indispensable : le client HTTP de Dart (utilisé par Dio)
  /// n'applique pas la configuration de sécurité réseau d'Android.
  static const cleartextHosts = {'10.0.2.2'};

  static const _apiBaseUrlFromEnvironment = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: defaultApiBaseUrl,
  );

  /// Construit la configuration à partir des `--dart-define`.
  factory AppConfig.fromEnvironment() =>
      AppConfig.fromValues(apiBaseUrl: _apiBaseUrlFromEnvironment, isRelease: kReleaseMode);

  /// Valide les valeurs fournies ; lève [ArgumentError] si elles sont refusées.
  ///
  /// HTTPS est toujours accepté. HTTP ne l'est que vers [cleartextHosts], et
  /// jamais en build release.
  factory AppConfig.fromValues({required String apiBaseUrl, required bool isRelease}) {
    final uri = Uri.tryParse(apiBaseUrl.trim());
    if (uri == null || !uri.hasAuthority || !(uri.isScheme('http') || uri.isScheme('https'))) {
      throw ArgumentError.value(apiBaseUrl, 'apiBaseUrl', 'URL HTTP(S) absolue attendue');
    }
    if (uri.isScheme('http')) {
      if (isRelease) {
        throw ArgumentError.value(apiBaseUrl, 'apiBaseUrl', 'HTTPS obligatoire en build release');
      }
      if (!cleartextHosts.contains(uri.host)) {
        throw ArgumentError.value(
          apiBaseUrl,
          'apiBaseUrl',
          'HTTP non chiffré autorisé uniquement vers ${cleartextHosts.join(', ')}',
        );
      }
    }
    return AppConfig._(uri);
  }

  final Uri apiBaseUrl;
}

/// Configuration courante. `main()` la valide au démarrage et la fournit ici.
final appConfigProvider = Provider<AppConfig>((ref) => AppConfig.fromEnvironment());
