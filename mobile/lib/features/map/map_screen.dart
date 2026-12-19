import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../app/routes.dart';
import '../../core/constants/app_strings.dart';
import '../../core/widgets/demo_data_chip.dart';
import '../../core/widgets/state_views.dart';
import '../../data/models/place.dart';
import '../itinerary/itinerary_providers.dart';
import '../places/places_providers.dart';
import '../places/widgets/place_cards.dart';
import 'widgets/marrakech_map.dart';

/// Carte d'ensemble : tous les lieux et le parcours de l'itinéraire.
class MapScreen extends ConsumerStatefulWidget {
  const MapScreen({super.key});

  @override
  ConsumerState<MapScreen> createState() => _MapScreenState();
}

class _MapScreenState extends ConsumerState<MapScreen> {
  String? _selectedId;

  @override
  Widget build(BuildContext context) {
    final places = ref.watch(placesProvider);
    final path = ref.watch(itinerarySummaryProvider).value?.path ?? const [];

    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.mapTitle)),
      body: switch (places) {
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
        AsyncData(:final value) => _buildMap(value, path),
        _ => const LoadingView(),
      },
    );
  }

  Widget _buildMap(List<Place> places, List<GeoPoint> path) {
    final selected = places.where((place) => place.id == _selectedId).firstOrNull;
    return Stack(
      children: [
        Positioned.fill(
          child: MarrakechMap(
            places: places,
            path: path,
            selectedPlaceId: _selectedId,
            onPlaceTap: (place) => setState(() => _selectedId = place.id),
            bottomPadding: selected == null ? 0 : 130,
          ),
        ),
        Positioned(
          top: 12,
          left: 12,
          right: 12,
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              const DemoDataChip(),
              if (path.length >= 2)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.92),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.timeline, size: 16, color: Theme.of(context).colorScheme.primary),
                      const SizedBox(width: 6),
                      const Text(AppStrings.mapItineraryLegend, style: TextStyle(fontSize: 12)),
                    ],
                  ),
                ),
            ],
          ),
        ),
        if (selected != null)
          Align(
            alignment: Alignment.bottomCenter,
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: PlaceListCard(
                place: selected,
                onTap: () => context.go(AppRoutes.placeDetails(selected.id)),
                trailing: IconButton(
                  tooltip: 'Fermer',
                  onPressed: () => setState(() => _selectedId = null),
                  icon: const Icon(Icons.close),
                ),
              ),
            ),
          ),
      ],
    );
  }
}
