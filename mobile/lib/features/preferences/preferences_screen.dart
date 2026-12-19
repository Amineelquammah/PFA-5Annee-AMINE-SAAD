import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import '../recommendations/recommendations_providers.dart';
import '../recommendations/widgets/preferences_form.dart';

/// Préférences en plein écran (depuis l'accueil). Elles sont partagées avec
/// l'onglet « Pour vous », qui les utilise pour générer les recommandations.
class PreferencesScreen extends ConsumerWidget {
  const PreferencesScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      appBar: AppBar(
        title: const Text(AppStrings.preferencesTitle),
        actions: [
          TextButton(
            onPressed: () => ref.read(preferencesProvider.notifier).reset(),
            child: const Text(AppStrings.resetPreferences),
          ),
        ],
      ),
      body: const SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(20, 8, 20, 24),
        child: PreferencesForm(),
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
          child: FilledButton.icon(
            key: const Key('save-preferences'),
            onPressed: () {
              ref.read(recommendationsProvider.notifier).generate();
              context.go(AppRoutes.recommendations);
            },
            icon: const Icon(Icons.auto_awesome),
            label: const Text(AppStrings.savePreferences),
          ),
        ),
      ),
    );
  }
}
