import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import '../../core/constants/cuisine_labels.dart';
import '../../core/theme/app_colors.dart';
import '../../core/widgets/fade_slide_in.dart';
import '../../core/widgets/state_views.dart';
import '../../data/models/place.dart';
import '../../data/models/sourced_value.dart';
import '../itinerary/itinerary_providers.dart';
import '../places/places_providers.dart';
import '../places/widgets/place_cards.dart';
import '../places/widgets/place_illustration.dart';
import '../places/widgets/provenance.dart';

/// Fiche d'un lieu : visuel, description, informations pratiques et ajout à
/// l'itinéraire. Chaque information manquante est signalée explicitement.
class PlaceDetailsScreen extends ConsumerWidget {
  const PlaceDetailsScreen({required this.placeId, super.key});

  /// Identifiant du lieu, tel qu'il apparaît dans l'adresse de navigation.
  final String placeId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final place = ref.watch(placeByIdProvider(placeId));
    return switch (place) {
      AsyncData(value: final Place place) => _PlaceDetailsView(place: place),
      AsyncData() => _Message(
        child: StateMessageView(
          icon: Icons.wrong_location_outlined,
          title: AppStrings.placeNotFound,
          message: AppStrings.placeNotFoundMessage,
          actions: [
            StateAction(
              label: AppStrings.backToExplore,
              icon: Icons.explore_outlined,
              onPressed: () => context.go(AppRoutes.explore),
            ),
          ],
        ),
      ),
      AsyncError() => _Message(
        child: StateMessageView(
          isError: true,
          icon: Icons.cloud_off,
          title: AppStrings.placesError,
          message: AppStrings.placesErrorMessage,
          actions: [
            StateAction(
              label: AppStrings.retry,
              icon: Icons.refresh,
              onPressed: () => ref.invalidate(placeByIdProvider(placeId)),
            ),
          ],
        ),
      ),
      _ => const _Message(child: LoadingView()),
    };
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text(AppStrings.placeDetailsTitle)),
    body: child,
  );
}

class _PlaceDetailsView extends ConsumerWidget {
  const _PlaceDetailsView({required this.place});

  final Place place;

  void _toggle(BuildContext context, WidgetRef ref) {
    final added = ref.read(itineraryProvider.notifier).toggle(place.id);
    // Routeur capturé maintenant : la SnackBar peut survivre à cet écran.
    final router = GoRouter.of(context);
    final messenger = ScaffoldMessenger.of(context)..hideCurrentSnackBar();
    messenger.showSnackBar(
      SnackBar(
        persist: false,
        content: Text(added ? AppStrings.addedToItinerary : AppStrings.removedFromItinerary),
        action: added
            ? SnackBarAction(
                label: AppStrings.viewItinerary,
                onPressed: () => router.go(AppRoutes.itinerary),
              )
            : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final inItinerary = ref.watch(itineraryProvider).contains(place.id);

    return Scaffold(
      body: CustomScrollView(
        slivers: [
          SliverAppBar(
            pinned: true,
            expandedHeight: 280,
            title: const Text(AppStrings.placeDetailsTitle),
            backgroundColor: theme.colorScheme.surface,
            flexibleSpace: FlexibleSpaceBar(
              collapseMode: CollapseMode.parallax,
              background: Stack(
                fit: StackFit.expand,
                children: [
                  PlaceIllustration.forPlace(place, showLabel: true),
                  // Voile en haut pour garder le titre et le bouton retour lisibles.
                  DecoratedBox(
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        begin: Alignment.topCenter,
                        end: Alignment.center,
                        colors: [AppColors.cream.withValues(alpha: 0.85), Colors.transparent],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          SliverPadding(
            padding: const EdgeInsets.fromLTRB(20, 20, 20, 120),
            sliver: SliverList.list(
              children: [
                FadeSlideIn(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      CategoryPill(place.category),
                      const SizedBox(height: 10),
                      Text(place.name, style: theme.textTheme.headlineSmall),
                      const SizedBox(height: 8),
                      Text(
                        AppStrings.demoDataNotice,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 24),
                Text(AppStrings.aboutPlace, style: theme.textTheme.titleMedium),
                const SizedBox(height: 8),
                if (place.description case final description?)
                  Text(description, style: theme.textTheme.bodyLarge)
                else
                  const _MissingNote(AppStrings.noDescription),
                const SizedBox(height: 24),
                Text(AppStrings.practicalInfo, style: theme.textTheme.titleMedium),
                const SizedBox(height: 12),
                Card(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Column(
                      children: [
                        _InfoRow(
                          icon: Icons.location_on_outlined,
                          title: AppStrings.address,
                          value: place.address,
                          missing: AppStrings.noAddress,
                        ),
                        const Divider(indent: 56),
                        _InfoRow(
                          icon: Icons.payments_outlined,
                          title: AppStrings.price,
                          value: place.price == CostStatus.unknown
                              ? null
                              : ProvenanceText.price(place),
                          missing: AppStrings.noPrice,
                          source: place.knownCost,
                          note: place.price == CostStatus.paidUnknown
                              ? AppStrings.paidUnknownNote
                              : null,
                        ),
                        const Divider(indent: 56),
                        _InfoRow(
                          icon: Icons.schedule,
                          title: AppStrings.estimatedDuration,
                          value: place.visitDuration == null
                              ? null
                              : ProvenanceText.duration(place.visitDuration),
                          missing: '${AppStrings.missingInfo} : durée non renseignée',
                          source: place.visitDuration,
                        ),
                        const Divider(indent: 56),
                        _HoursRow(hours: place.openingHours),
                        // Facultatifs : la ligne n'apparaît que si OSM fournit la valeur.
                        if (place.cuisine case final cuisine?) ...[
                          const Divider(indent: 56),
                          _OptionalRow(
                            icon: Icons.restaurant_menu,
                            title: AppStrings.cuisine,
                            value: CuisineLabels.format(cuisine),
                          ),
                        ],
                        if (place.phone case final phone?) ...[
                          const Divider(indent: 56),
                          _OptionalRow(
                            icon: Icons.phone_outlined,
                            title: AppStrings.phone,
                            value: phone.split(';').map((number) => number.trim()).join('\n'),
                          ),
                        ],
                        if (place.website case final website?) ...[
                          const Divider(indent: 56),
                          _OptionalRow(
                            icon: Icons.language,
                            title: AppStrings.website,
                            value: website,
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 16),
                OutlinedButton.icon(
                  onPressed: () {
                    ref.read(exploreFilterProvider.notifier).focusOnMap(place.id);
                    context.go(AppRoutes.explore);
                  },
                  icon: const Icon(Icons.map_outlined),
                  label: const Text(AppStrings.showOnMap),
                ),
              ],
            ),
          ),
        ],
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
          child: AnimatedSwitcher(
            duration: const Duration(milliseconds: 200),
            child: inItinerary
                ? OutlinedButton.icon(
                    key: const Key('remove-from-itinerary'),
                    style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(54)),
                    onPressed: () => _toggle(context, ref),
                    icon: const Icon(Icons.check_circle),
                    label: const Text(AppStrings.removeFromItinerary),
                  )
                : FilledButton.icon(
                    key: const Key('add-to-itinerary'),
                    style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(54)),
                    onPressed: () => _toggle(context, ref),
                    icon: const Icon(Icons.add_location_alt_outlined),
                    label: const Text(AppStrings.addToItinerary),
                  ),
          ),
        ),
      ),
    );
  }
}

class _MissingNote extends StatelessWidget {
  const _MissingNote(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(Icons.info_outline, size: 18, color: colors.onSurfaceVariant),
        const SizedBox(width: 6),
        Expanded(
          child: Text(
            text,
            style: Theme.of(context).textTheme.bodyMedium
                ?.copyWith(color: colors.onSurfaceVariant, fontStyle: FontStyle.italic),
          ),
        ),
      ],
    );
  }
}

class _InfoRow extends StatelessWidget {
  const _InfoRow({
    required this.icon,
    required this.title,
    required this.value,
    required this.missing,
    this.source,
    this.note,
  });

  final IconData icon;
  final String title;
  final String? value;
  final String missing;
  final SourcedValue<Object?>? source;

  /// Précision affichée sous la valeur quand elle n'a pas de [source].
  final String? note;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    return ListTile(
      leading: Icon(icon, color: theme.colorScheme.primary),
      title: Row(
        children: [
          Flexible(child: Text(title, style: muted)),
          if (source != null) ...[const SizedBox(width: 8), ProvenanceBadge(source!.origin)],
        ],
      ),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const SizedBox(height: 2),
          if (value != null)
            Text(value!, style: theme.textTheme.titleMedium)
          else
            _MissingNote(missing),
          if (source != null) ...[
            const SizedBox(height: 2),
            Text(ProvenanceText.explanation(source!), style: muted),
          ] else if (note != null) ...[
            const SizedBox(height: 2),
            Text(note!, style: muted),
          ],
        ],
      ),
    );
  }
}

/// Information facultative, en texte sélectionnable pour pouvoir la copier.
class _OptionalRow extends StatelessWidget {
  const _OptionalRow({required this.icon, required this.title, required this.value});

  final IconData icon;
  final String title;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListTile(
      leading: Icon(icon, color: theme.colorScheme.primary),
      title: Text(
        title,
        style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
      ),
      subtitle: Padding(
        padding: const EdgeInsets.only(top: 2),
        child: SelectableText(value, style: theme.textTheme.titleMedium),
      ),
    );
  }
}

class _HoursRow extends StatelessWidget {
  const _HoursRow({required this.hours});

  final OpeningHoursInfo? hours;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    final hours = this.hours;
    return ListTile(
      leading: Icon(Icons.access_time, color: theme.colorScheme.primary),
      title: Row(
        children: [
          Flexible(child: Text(AppStrings.openingHours, style: muted)),
          if (hours != null) ...[const SizedBox(width: 8), ProvenanceBadge(hours.origin)],
        ],
      ),
      subtitle: hours == null
          ? const Padding(
              padding: EdgeInsets.only(top: 2),
              child: _MissingNote(AppStrings.noOpeningHours),
            )
          : Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const SizedBox(height: 2),
                for (final line in hours.lines)
                  Text(
                    hours.isAssumed ? 'Hypothèse : $line' : line,
                    style: theme.textTheme.titleMedium,
                  ),
                const SizedBox(height: 2),
                Text(
                  hours.isAssumed
                      ? '${AppStrings.assumedHoursNote}${hours.basis == null ? '' : ' (${hours.basis})'}'
                      : AppStrings.osmHoursNote,
                  style: muted,
                ),
              ],
            ),
    );
  }
}
