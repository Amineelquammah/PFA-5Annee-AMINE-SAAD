import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import '../../core/widgets/demo_data_chip.dart';
import '../../core/widgets/fade_slide_in.dart';
import '../../core/widgets/state_views.dart';
import '../../data/models/place.dart';
import '../map/widgets/marrakech_map.dart';
import '../places/places_providers.dart';
import '../places/widgets/category_style.dart';
import '../places/widgets/place_cards.dart';

/// Exploration des lieux : carte interactive ou liste, filtres et recherche.
class ExploreScreen extends ConsumerStatefulWidget {
  const ExploreScreen({super.key});

  @override
  ConsumerState<ExploreScreen> createState() => _ExploreScreenState();
}

class _ExploreScreenState extends ConsumerState<ExploreScreen> {
  final _search = TextEditingController();
  String? _selectedId;

  @override
  void initState() {
    super.initState();
    _search.text = ref.read(exploreFilterProvider).query;
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  void _openPlace(Place place) => context.go(AppRoutes.placeDetails(place.id));

  @override
  Widget build(BuildContext context) {
    final filter = ref.watch(exploreFilterProvider);
    final controller = ref.read(exploreFilterProvider.notifier);
    final results = ref.watch(filteredPlacesProvider);

    // Recherche ou lieu ciblé venant d'un autre écran : on synchronise le champ.
    ref.listen(exploreFilterProvider, (previous, next) {
      if (_search.text != next.query) _search.text = next.query;
      if (next.focusedPlaceId != null) setState(() => _selectedId = next.focusedPlaceId);
    });
    final selectedId = filter.focusedPlaceId ?? _selectedId;

    return Scaffold(
      appBar: AppBar(
        title: const Text(AppStrings.exploreTitle),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: SegmentedButton<bool>(
              key: const Key('explore-view-toggle'),
              showSelectedIcon: false,
              segments: const [
                ButtonSegment(
                  value: false,
                  icon: Icon(Icons.map_outlined),
                  label: Text(AppStrings.showMap),
                ),
                ButtonSegment(
                  value: true,
                  icon: Icon(Icons.view_list),
                  label: Text(AppStrings.showList),
                ),
              ],
              selected: {filter.showList},
              onSelectionChanged: (value) => controller.setShowList(value.first),
            ),
          ),
        ],
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 10),
            child: TextField(
              key: const Key('explore-search'),
              controller: _search,
              textInputAction: TextInputAction.search,
              onChanged: controller.setQuery,
              decoration: InputDecoration(
                hintText: AppStrings.searchHint,
                prefixIcon: const Icon(Icons.search),
                suffixIcon: filter.query.isEmpty
                    ? null
                    : IconButton(
                        tooltip: 'Effacer',
                        onPressed: () {
                          _search.clear();
                          controller.setQuery('');
                        },
                        icon: const Icon(Icons.close),
                      ),
              ),
            ),
          ),
          SizedBox(
            height: 44,
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16),
              child: Row(
                children: [
                  _FilterChip(
                    label: AppStrings.allCategories,
                    icon: Icons.apps,
                    selected: filter.category == null,
                    onSelected: () => controller.setCategory(null),
                  ),
                  for (final category in PlaceCategory.values)
                    _FilterChip(
                      label: category.pluralLabel,
                      icon: category.icon,
                      selected: filter.category == category,
                      onSelected: () =>
                          controller.setCategory(filter.category == category ? null : category),
                    ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 8),
          Expanded(
            child: switch (results) {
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
              AsyncData(:final value) when value.isEmpty => StateMessageView(
                icon: Icons.search_off,
                title: AppStrings.noResults,
                message: AppStrings.noResultsMessage,
                actions: [
                  StateAction(
                    label: AppStrings.resetFilters,
                    icon: Icons.filter_alt_off_outlined,
                    onPressed: () {
                      _search.clear();
                      controller.reset();
                    },
                  ),
                ],
              ),
              AsyncData(:final value) => AnimatedSwitcher(
                duration: const Duration(milliseconds: 250),
                // La carte doit occuper tout l'espace : le Stack par défaut
                // d'AnimatedSwitcher lui donnerait une taille nulle.
                layoutBuilder: (current, previous) =>
                    Stack(fit: StackFit.expand, children: [...previous, ?current]),
                child: filter.showList
                    ? _PlaceList(key: const Key('explore-list'), places: value, onOpen: _openPlace)
                    : _MapView(
                        key: const Key('explore-map'),
                        places: value,
                        selectedId: value.any((place) => place.id == selectedId)
                            ? selectedId
                            : null,
                        onSelect: (place) {
                          controller.clearFocus();
                          setState(() => _selectedId = place.id);
                        },
                        onClose: () {
                          controller.clearFocus();
                          setState(() => _selectedId = null);
                        },
                        onOpen: _openPlace,
                      ),
              ),
              _ => const LoadingView(message: AppStrings.loading),
            },
          ),
        ],
      ),
    );
  }
}

class _FilterChip extends StatelessWidget {
  const _FilterChip({
    required this.label,
    required this.icon,
    required this.selected,
    required this.onSelected,
  });

  final String label;
  final IconData icon;
  final bool selected;
  final VoidCallback onSelected;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: FilterChip(
        selected: selected,
        showCheckmark: false,
        avatar: Icon(icon, size: 18, color: selected ? colors.onPrimary : colors.primary),
        label: Text(label),
        labelStyle: TextStyle(
          color: selected ? colors.onPrimary : colors.onSurface,
          fontWeight: FontWeight.w700,
        ),
        onSelected: (_) => onSelected(),
      ),
    );
  }
}

class _PlaceList extends StatelessWidget {
  const _PlaceList({required this.places, required this.onOpen, super.key});

  final List<Place> places;
  final ValueChanged<Place> onOpen;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ListView.separated(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
      itemCount: places.length + 1,
      separatorBuilder: (_, _) => const SizedBox(height: 12),
      itemBuilder: (context, index) {
        if (index == 0) {
          return Text(
            '${AppStrings.resultsCount(places.length)} · ${AppStrings.demoDataNotice}',
            style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant),
          );
        }
        final place = places[index - 1];
        return FadeSlideIn(
          delay: Duration(milliseconds: 40 * (index - 1).clamp(0, 6)),
          child: PlaceListCard(place: place, onTap: () => onOpen(place)),
        );
      },
    );
  }
}

class _MapView extends StatelessWidget {
  const _MapView({
    required this.places,
    required this.selectedId,
    required this.onSelect,
    required this.onClose,
    required this.onOpen,
    super.key,
  });

  final List<Place> places;
  final String? selectedId;
  final ValueChanged<Place> onSelect;
  final VoidCallback onClose;
  final ValueChanged<Place> onOpen;

  @override
  Widget build(BuildContext context) {
    final selected = places.where((place) => place.id == selectedId).firstOrNull;
    return Stack(
      children: [
        Positioned.fill(
          child: MarrakechMap(
            places: places,
            selectedPlaceId: selectedId,
            onPlaceTap: onSelect,
            bottomPadding: selected == null ? 0 : 130,
          ),
        ),
        const Positioned(top: 12, left: 12, child: DemoDataChip()),
        AnimatedSwitcher(
          duration: const Duration(milliseconds: 220),
          transitionBuilder: (child, animation) => SlideTransition(
            position: Tween(begin: const Offset(0, 1), end: Offset.zero).animate(animation),
            child: child,
          ),
          child: selected == null
              ? const SizedBox.shrink()
              : Align(
                  key: ValueKey(selected.id),
                  alignment: Alignment.bottomCenter,
                  child: Padding(
                    padding: const EdgeInsets.all(12),
                    child: PlaceListCard(
                      key: const Key('map-preview'),
                      place: selected,
                      onTap: () => onOpen(selected),
                      trailing: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          IconButton(
                            tooltip: 'Fermer',
                            onPressed: onClose,
                            icon: const Icon(Icons.close),
                          ),
                          IconButton.filled(
                            tooltip: AppStrings.openPlace,
                            onPressed: () => onOpen(selected),
                            icon: const Icon(Icons.arrow_forward),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
        ),
      ],
    );
  }
}
