import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import '../../core/theme/app_colors.dart';
import '../../core/widgets/fade_slide_in.dart';
import '../../core/widgets/state_views.dart';
import '../../data/models/user_preferences.dart';
import '../../data/services/recommendation_service.dart';
import '../itinerary/itinerary_providers.dart';
import '../places/widgets/place_cards.dart';
import 'recommendations_providers.dart';
import 'widgets/preferences_form.dart';

/// Recommandations : préférences du visiteur puis lieux proposés.
class RecommendationsScreen extends ConsumerWidget {
  const RecommendationsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final result = ref.watch(recommendationsProvider);
    final simulated = ref.watch(recommendationServiceProvider).isSimulated;

    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.recommendationsTitle)),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(20, 4, 20, 32),
        children: [
          Text(
            AppStrings.recommendationsIntro,
            style: theme.textTheme.bodyLarge?.copyWith(color: theme.colorScheme.onSurfaceVariant),
          ),
          if (simulated) ...[const SizedBox(height: 12), const _SimulatedNotice()],
          const SizedBox(height: 20),
          const Card(
            child: Padding(padding: EdgeInsets.all(18), child: PreferencesForm()),
          ),
          const SizedBox(height: 16),
          FilledButton.icon(
            key: const Key('generate-recommendations'),
            onPressed: result.isLoading
                ? null
                : () => ref.read(recommendationsProvider.notifier).generate(),
            icon: const Icon(Icons.auto_awesome),
            label: const Text(AppStrings.generateRecommendations),
          ),
          const SizedBox(height: 24),
          AnimatedSwitcher(
            duration: const Duration(milliseconds: 250),
            child: switch (result) {
              AsyncLoading() => const Padding(padding: EdgeInsets.all(24), child: LoadingView()),
              AsyncError() => StateMessageView(
                compact: true,
                isError: true,
                icon: Icons.error_outline,
                title: AppStrings.recommendationsError,
                message: AppStrings.placesErrorMessage,
                actions: [
                  StateAction(
                    label: AppStrings.retry,
                    icon: Icons.refresh,
                    onPressed: () => ref.read(recommendationsProvider.notifier).generate(),
                  ),
                ],
              ),
              AsyncData(value: final RecommendationResult result) when result.items.isEmpty =>
                const StateMessageView(
                  key: Key('no-recommendations'),
                  compact: true,
                  icon: Icons.travel_explore,
                  title: AppStrings.noRecommendations,
                  message: AppStrings.noRecommendationsMessage,
                ),
              AsyncData(value: final RecommendationResult result) => _Results(result: result),
              _ => const SizedBox.shrink(),
            },
          ),
        ],
      ),
    );
  }
}

class _SimulatedNotice extends StatelessWidget {
  const _SimulatedNotice();

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppColors.ochre.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.science_outlined, size: 20, color: AppColors.ochre),
          const SizedBox(width: 10),
          Expanded(
            child: Text(AppStrings.simulatedNotice, style: Theme.of(context).textTheme.bodySmall),
          ),
        ],
      ),
    );
  }
}

class _Results extends ConsumerWidget {
  const _Results({required this.result});

  final RecommendationResult result;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final itinerary = ref.watch(itineraryProvider);
    final controller = ref.read(itineraryProvider.notifier);
    final list = result.items;
    final plan = result.plan;
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);

    return Column(
      key: const Key('recommendation-results'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(AppStrings.recommendationsReady, style: theme.textTheme.titleLarge),
        const SizedBox(height: 4),
        Text(
          '${AppStrings.resultsCount(list.length)} · ${plan.length} dans votre programme',
          style: muted,
        ),
        const SizedBox(height: 6),
        Row(
          key: const Key('recommendation-method'),
          children: [
            Icon(
              result.method == RecommendationMethod.semantic ? Icons.auto_awesome : Icons.tune,
              size: 16,
              color: theme.colorScheme.primary,
            ),
            const SizedBox(width: 6),
            Expanded(child: Text('Classement : ${result.method.label}', style: muted)),
          ],
        ),
        for (final warning in result.warnings) ...[
          const SizedBox(height: 6),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Icon(Icons.info_outline, size: 16, color: AppColors.ochre),
              const SizedBox(width: 6),
              Expanded(child: Text(warning, style: muted)),
            ],
          ),
        ],
        const SizedBox(height: 12),
        for (final (index, item) in list.indexed) ...[
          FadeSlideIn(
            delay: Duration(milliseconds: 50 * index.clamp(0, 6)),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                PlaceListCard(
                  place: item.place,
                  onTap: () => context.go(AppRoutes.placeDetails(item.place.id)),
                  trailing: IconButton(
                    tooltip: itinerary.contains(item.place.id)
                        ? AppStrings.removeFromItinerary
                        : AppStrings.addToItinerary,
                    onPressed: () => controller.toggle(item.place.id),
                    icon: Icon(
                      itinerary.contains(item.place.id)
                          ? Icons.check_circle
                          : Icons.add_circle_outline,
                      color: theme.colorScheme.primary,
                    ),
                  ),
                ),
                if (item.inPlan)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(12, 6, 12, 0),
                    child: Text(
                      'Dans votre programme (budget et temps respectés)',
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: theme.colorScheme.primary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(12, 6, 12, 0),
                  child: Text(
                    item.reasons.join(' · '),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 14),
        ],
        OutlinedButton.icon(
          key: const Key('add-all-recommendations'),
          onPressed: () {
            controller.addAll((plan.isEmpty ? list : plan).map((item) => item.place.id));
            final router = GoRouter.of(context);
            ScaffoldMessenger.of(context)
              ..hideCurrentSnackBar()
              ..showSnackBar(
                SnackBar(
                  persist: false,
                  content: const Text(AppStrings.addedAllToItinerary),
                  action: SnackBarAction(
                    label: AppStrings.viewItinerary,
                    onPressed: () => router.go(AppRoutes.itinerary),
                  ),
                ),
              );
          },
          icon: const Icon(Icons.playlist_add),
          label: const Text(AppStrings.addAllToItinerary),
        ),
      ],
    );
  }
}
