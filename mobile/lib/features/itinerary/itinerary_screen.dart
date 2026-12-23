import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import '../../core/theme/app_colors.dart';
import '../../core/theme/app_theme.dart';
import '../../core/utils/formatters.dart';
import '../../core/widgets/state_views.dart';
import '../../data/models/place.dart';
import '../../data/api/api_exception.dart';
import '../../data/services/itinerary_service.dart';
import '../map/widgets/marrakech_map.dart';
import '../places/places_providers.dart';
import '../places/widgets/place_cards.dart';
import 'itinerary_providers.dart';

/// Mon itinéraire : étapes, ordre de visite, tracé et totaux estimés.
class ItineraryScreen extends ConsumerStatefulWidget {
  const ItineraryScreen({super.key});

  @override
  ConsumerState<ItineraryScreen> createState() => _ItineraryScreenState();
}

class _ItineraryScreenState extends ConsumerState<ItineraryScreen> {
  bool _recalculating = false;

  Future<void> _recalculate(List<Place> stops) async {
    final messenger = ScaffoldMessenger.of(context);
    final service = ref.read(itineraryServiceProvider);
    setState(() => _recalculating = true);
    try {
      final plan = await service.plan(stops);
      final unchanged = plan.placeIds.indexed.every((entry) => stops[entry.$1].id == entry.$2);
      ref.read(itineraryProvider.notifier).setOrder(plan.placeIds);
      ref.read(routePlanProvider.notifier).set(plan);
      messenger
        ..hideCurrentSnackBar()
        ..showSnackBar(
          SnackBar(
            persist: false,
            content: Text(
              unchanged
                  ? '${AppStrings.orderUnchanged} · ${plan.methodLabel}'
                  : '${AppStrings.orderUpdated} · ${plan.methodLabel}',
            ),
          ),
        );
    } on ApiException catch (error) {
      messenger
        ..hideCurrentSnackBar()
        ..showSnackBar(
          SnackBar(persist: false, content: Text('Calcul impossible : ${error.message}')),
        );
    } finally {
      if (mounted) setState(() => _recalculating = false);
    }
  }

  Future<void> _confirmClear() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text(AppStrings.clearItinerary),
        content: const Text(AppStrings.clearItineraryConfirm),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text(AppStrings.cancel),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text(AppStrings.clear),
          ),
        ],
      ),
    );
    if (confirmed ?? false) ref.read(itineraryProvider.notifier).clear();
  }

  @override
  Widget build(BuildContext context) {
    final summary = ref.watch(itinerarySummaryProvider);
    final hasStops = ref.watch(itineraryProvider).isNotEmpty;

    return Scaffold(
      appBar: AppBar(
        title: const Text(AppStrings.itineraryTitle),
        actions: [
          if (hasStops)
            IconButton(
              tooltip: AppStrings.clearItinerary,
              onPressed: _confirmClear,
              icon: const Icon(Icons.delete_sweep_outlined),
            ),
        ],
      ),
      body: switch (summary) {
        AsyncError() => StateMessageView(
          isError: true,
          icon: Icons.cloud_off,
          title: AppStrings.placesError,
          message: AppStrings.placesErrorMessage,
          actions: [
            StateAction(
              label: AppStrings.retry,
              icon: Icons.refresh,
              onPressed: () => ref.invalidate(placesProvider),
            ),
          ],
        ),
        AsyncData(:final value) when value.stops.isEmpty => StateMessageView(
          key: const Key('itinerary-empty'),
          icon: Icons.route_outlined,
          title: AppStrings.itineraryEmpty,
          message: AppStrings.itineraryEmptyMessage,
          actions: [
            StateAction(
              label: AppStrings.exploreAction,
              icon: Icons.explore_outlined,
              onPressed: () => context.go(AppRoutes.explore),
            ),
            StateAction(
              label: AppStrings.recommendationsAction,
              icon: Icons.auto_awesome_outlined,
              onPressed: () => context.go(AppRoutes.recommendations),
            ),
          ],
        ),
        AsyncData(:final value) => _ItineraryContent(
          summary: value,
          recalculating: _recalculating,
          onRecalculate: () => _recalculate(value.stops),
        ),
        _ => const LoadingView(),
      },
    );
  }
}

class _ItineraryContent extends ConsumerWidget {
  const _ItineraryContent({
    required this.summary,
    required this.recalculating,
    required this.onRecalculate,
  });

  final ItinerarySummary summary;
  final bool recalculating;
  final VoidCallback onRecalculate;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final stops = summary.stops;
    final controller = ref.read(itineraryProvider.notifier);

    return ReorderableListView.builder(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 32),
      header: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            height: 230,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(AppTheme.cardRadius),
              child: MarrakechMap(
                key: const Key('itinerary-map'),
                places: stops,
                path: summary.path,
                numbered: true,
                onPlaceTap: (place) => context.go(AppRoutes.placeDetails(place.id)),
              ),
            ),
          ),
          const SizedBox(height: 14),
          _SummaryCard(summary: summary),
          const SizedBox(height: 12),
          FilledButton.icon(
            key: const Key('recalculate-order'),
            onPressed:
                stops.length < 2 || stops.length > ApiItineraryService.maxStops || recalculating
                ? null
                : onRecalculate,
            icon: const Icon(Icons.auto_fix_high),
            label: const Text(AppStrings.recalculateOrder),
          ),
          if (stops.length < 2 || stops.length > ApiItineraryService.maxStops) ...[
            const SizedBox(height: 4),
            Text(
              stops.length < 2
                  ? 'Ajoutez au moins deux lieux pour calculer l’itinéraire.'
                  : 'Au plus ${ApiItineraryService.maxStops} lieux par itinéraire.',
              textAlign: TextAlign.center,
              style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
            ),
          ],
          const SizedBox(height: 22),
          Text(AppStrings.visitOrder, style: theme.textTheme.titleLarge),
          Text(
            AppStrings.visitOrderHint,
            style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
          ),
          const SizedBox(height: 10),
        ],
      ),
      itemCount: stops.length,
      onReorderItem: controller.move,
      itemBuilder: (context, index) {
        final place = stops[index];
        return Padding(
          key: ValueKey(place.id),
          padding: const EdgeInsets.only(bottom: 10),
          child: Row(
            children: [
              Container(
                width: 30,
                height: 30,
                alignment: Alignment.center,
                decoration: BoxDecoration(color: theme.colorScheme.primary, shape: BoxShape.circle),
                child: Text(
                  '${index + 1}',
                  style: TextStyle(color: theme.colorScheme.onPrimary, fontWeight: FontWeight.w800),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: PlaceListCard(
                  place: place,
                  onTap: () => context.go(AppRoutes.placeDetails(place.id)),
                  trailing: IconButton(
                    tooltip: AppStrings.removeFromItinerary,
                    onPressed: () => controller.remove(place.id),
                    icon: const Icon(Icons.remove_circle_outline),
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _SummaryCard extends StatelessWidget {
  const _SummaryCard({required this.summary});

  final ItinerarySummary summary;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    final missing = summary.missingCostCount + summary.missingDurationCount;
    return Card(
      key: const Key('itinerary-summary'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: _Metric(
                    icon: Icons.payments_outlined,
                    label: AppStrings.totalCost,
                    value: summary.totalCostMad == 0
                        ? (summary.missingCostCount > 0 ? AppStrings.noPrice : 'Gratuit')
                        : '≈ ${Formatters.cost(summary.totalCostMad)}',
                  ),
                ),
                Expanded(
                  child: _Metric(
                    icon: Icons.schedule,
                    label: AppStrings.totalDuration,
                    value: '≈ ${Formatters.duration(summary.totalMinutes)}',
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Text(
              '${AppStrings.stopsCount(summary.stops.length)} · visites '
              '${Formatters.duration(summary.visitMinutes)} · marche ≈ '
              '${Formatters.duration(summary.walkingMinutes)} '
              '(${Formatters.distance(summary.distanceKm)}'
              '${summary.pathFollowsStreets ? ' à pied' : ' à vol d’oiseau'})',
              style: muted,
            ),
            if (summary.stops.isNotEmpty) ...[
              const SizedBox(height: 4),
              Text(
                'Départ : ${summary.stops.first.name} (premier lieu de la liste)',
                key: const Key('itinerary-start'),
                style: muted,
              ),
            ],
            if (summary.routeLabel case final label?) ...[
              const SizedBox(height: 4),
              Text(label, key: const Key('route-method'), style: muted),
            ],
            for (final warning in summary.routeWarnings) ...[
              const SizedBox(height: 4),
              Text(warning, style: muted),
            ],
            if (missing > 0) ...[
              const SizedBox(height: 4),
              Text(AppStrings.missingValues(missing), style: muted),
            ],
            if (!summary.pathFollowsStreets) ...[
              const SizedBox(height: 10),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.info_outline, size: 16, color: AppColors.ochre),
                  const SizedBox(width: 6),
                  Expanded(child: Text(AppStrings.straightLineNotice, style: muted)),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _Metric extends StatelessWidget {
  const _Metric({required this.icon, required this.label, required this.value});

  final IconData icon;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      children: [
        Container(
          width: 40,
          height: 40,
          decoration: BoxDecoration(
            color: theme.colorScheme.primary.withValues(alpha: 0.1),
            borderRadius: BorderRadius.circular(12),
          ),
          child: Icon(icon, color: theme.colorScheme.primary, size: 22),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                label,
                style: theme.textTheme.bodySmall?.copyWith(
                  color: theme.colorScheme.onSurfaceVariant,
                ),
              ),
              Text(value, style: theme.textTheme.titleMedium),
            ],
          ),
        ),
      ],
    );
  }
}
