import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/config/app_config.dart';
import '../../../core/constants/app_strings.dart';
import '../../../data/api/api_exception.dart';
import '../api_health_provider.dart';

/// Carte d'état de l'API backend : vérification en cours, disponible ou
/// indisponible, avec un bouton pour relancer la vérification.
///
/// « Disponible » n'est affiché qu'après une réponse `/health` valide
/// indiquant que le backend et toutes ses dépendances sont opérationnels.
class ApiStatusCard extends ConsumerWidget {
  const ApiStatusCard({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final health = ref.watch(apiHealthProvider);
    final apiUrl = ref.watch(appConfigProvider).apiBaseUrl.toString();
    final colors = Theme.of(context).colorScheme;
    // Riverpod conserve la valeur précédente en cas d'erreur : seule une
    // donnée courante (AsyncData) peut indiquer que l'API est disponible.
    final isAvailable = switch (health) {
      AsyncData(:final value, isLoading: false) => value.isAvailable,
      _ => false,
    };

    // Une nouvelle vérification masque le résultat précédent.
    final _ApiStatusView view = switch (health) {
      AsyncLoading() || AsyncValue(isLoading: true) => const _ApiStatusView.checking(),
      AsyncData(:final value) when value.isAvailable => _ApiStatusView(
        key: const Key('api-status-available'),
        icon: Icons.check_circle,
        iconColor: colors.primary,
        title: AppStrings.apiAvailable,
        message: AppStrings.apiAvailableDetail(value.version, value.environment),
      ),
      AsyncData(:final value) => _ApiStatusView(
        key: const Key('api-status-unavailable'),
        icon: Icons.warning_amber,
        iconColor: colors.error,
        title: AppStrings.apiUnavailable,
        message: AppStrings.apiDegraded(value.failingComponents.join(', ')),
      ),
      AsyncError(:final error) => _ApiStatusView(
        key: const Key('api-status-unavailable'),
        icon: Icons.cloud_off,
        iconColor: colors.error,
        title: AppStrings.apiUnavailable,
        message: _errorMessage(error, apiUrl),
      ),
    };

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            view,
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerRight,
              child: OutlinedButton.icon(
                onPressed: health.isLoading ? null : () => ref.invalidate(apiHealthProvider),
                icon: const Icon(Icons.refresh),
                label: Text(isAvailable ? AppStrings.apiRecheck : AppStrings.apiRetry),
              ),
            ),
          ],
        ),
      ),
    );
  }

  static String _errorMessage(Object error, String apiUrl) => switch (error) {
    NetworkException() => AppStrings.apiUnreachable(apiUrl),
    HttpStatusException(:final statusCode) => AppStrings.apiHttpError(statusCode),
    InvalidResponseException() => AppStrings.apiInvalidResponse,
    _ => AppStrings.apiUnexpectedError,
  };
}

class _ApiStatusView extends StatelessWidget {
  const _ApiStatusView({
    required this.icon,
    required this.iconColor,
    required this.title,
    required this.message,
    super.key,
  });

  const _ApiStatusView.checking()
    : icon = null,
      iconColor = null,
      title = AppStrings.apiChecking,
      message = null,
      super(key: const Key('api-status-checking'));

  final IconData? icon;
  final Color? iconColor;
  final String title;
  final String? message;

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox.square(
          dimension: 28,
          child: icon == null
              ? const Padding(padding: EdgeInsets.all(4), child: CircularProgressIndicator())
              : Icon(icon, color: iconColor, size: 28),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: textTheme.titleMedium),
              if (message != null) ...[
                const SizedBox(height: 4),
                Text(message!, style: textTheme.bodyMedium),
              ],
            ],
          ),
        ),
      ],
    );
  }
}
