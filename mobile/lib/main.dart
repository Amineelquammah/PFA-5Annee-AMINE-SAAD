import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import 'app/app.dart';
import 'core/config/app_config.dart';

void main() {
  // Validée avant tout affichage : une configuration refusée (HTTP hors
  // 10.0.2.2, HTTP en release…) arrête l'application avec un message clair.
  final config = AppConfig.fromEnvironment();
  runApp(
    ProviderScope(
      overrides: [appConfigProvider.overrideWith((ref) => config)],
      child: const MarrakechTourismeApp(),
    ),
  );
}
