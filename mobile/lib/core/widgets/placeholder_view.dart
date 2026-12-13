import 'package:material_ui/material_ui.dart';

import '../constants/app_strings.dart';

/// Contenu provisoire d'un écran dont la fonctionnalité n'est pas encore
/// développée. Il indique clairement à l'utilisateur ce qui est prévu.
class PlaceholderView extends StatelessWidget {
  const PlaceholderView({required this.icon, required this.message, super.key});

  final IconData icon;
  final String message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 64, color: theme.colorScheme.primary),
            const SizedBox(height: 16),
            Text(AppStrings.comingSoon, style: theme.textTheme.titleMedium),
            const SizedBox(height: 8),
            Text(message, textAlign: TextAlign.center, style: theme.textTheme.bodyMedium),
          ],
        ),
      ),
    );
  }
}
