import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import 'widgets/api_status_card.dart';

/// Écran d'accueil : présentation de l'application et accès aux préférences.
class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.homeTitle)),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Text(AppStrings.homeWelcome, style: textTheme.headlineSmall),
          const SizedBox(height: 12),
          Text(AppStrings.homeIntro, style: textTheme.bodyLarge),
          const SizedBox(height: 24),
          const ApiStatusCard(),
          const SizedBox(height: 24),
          FilledButton.icon(
            onPressed: () => context.push(AppRoutes.preferences),
            icon: const Icon(Icons.tune),
            label: const Text(AppStrings.homeSetPreferences),
          ),
        ],
      ),
    );
  }
}
