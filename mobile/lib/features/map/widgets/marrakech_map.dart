import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:latlong2/latlong.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/theme/app_colors.dart';
import '../../../data/models/place.dart';
import '../../../data/services/geo_distance.dart';
import '../../places/widgets/category_style.dart';

/// Configuration du fond de carte OpenStreetMap.
///
/// Les tuiles de `tile.openstreetmap.org` sont un service communautaire, sans
/// clé, soumis à la politique d'usage de l'OSMF
/// (https://operations.osmfoundation.org/policies/tiles/) : attribution
/// visible, User-Agent identifiant l'application, pas de téléchargement massif
/// ni de préchargement, aucune garantie de service. Il convient au
/// développement et à une démonstration ; une diffusion publique demandera un
/// fournisseur de tuiles dédié ou un serveur propre.
abstract final class OsmTiles {
  static const urlTemplate = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';

  /// Identifiant de l'application envoyé dans le User-Agent (exigé par l'OSMF).
  static const userAgentPackageName = 'ma.pfa.tourisme.marrakech_tourisme';
  static const attribution = '© Contributeurs OpenStreetMap';
}

/// Active le chargement des tuiles réseau. Les tests le désactivent pour ne
/// faire aucune requête ; la carte affiche alors un fond uni.
final mapTilesEnabledProvider = Provider<bool>((ref) => true);

/// Zone dans laquelle le centre de la carte peut se déplacer (agglomération).
final _marrakechArea = LatLngBounds(const LatLng(31.55, -8.12), const LatLng(31.72, -7.90));

LatLng _latLng(GeoPoint point) => LatLng(point.latitude, point.longitude);

/// Carte interactive de Marrakech : marqueurs de lieux et tracé facultatif.
class MarrakechMap extends ConsumerStatefulWidget {
  const MarrakechMap({
    required this.places,
    this.onPlaceTap,
    this.selectedPlaceId,
    this.path = const [],
    this.numbered = false,
    this.interactive = true,
    this.bottomPadding = 0,
    super.key,
  });

  final List<Place> places;
  final ValueChanged<Place>? onPlaceTap;
  final String? selectedPlaceId;

  /// Points du parcours à relier (itinéraire) ; vide = aucun tracé.
  final List<GeoPoint> path;

  /// Affiche le numéro d'ordre dans les marqueurs (itinéraire).
  final bool numbered;
  final bool interactive;

  /// Marge basse réservée à un panneau posé sur la carte (cadrage, attribution).
  final double bottomPadding;

  @override
  ConsumerState<MarrakechMap> createState() => _MarrakechMapState();
}

class _MarrakechMapState extends ConsumerState<MarrakechMap> {
  final _controller = MapController();
  bool _ready = false;

  @override
  void didUpdateWidget(MarrakechMap oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!_ready) return;
    final selected = widget.selectedPlaceId;
    if (selected != null && selected != oldWidget.selectedPlaceId) {
      for (final place in widget.places) {
        if (place.id == selected) {
          _controller.move(_latLng(place.location), 16);
          return;
        }
      }
    }
    final oldIds = oldWidget.places.map((place) => place.id).toList();
    final newIds = widget.places.map((place) => place.id).toList();
    if (!_sameList(oldIds, newIds) && widget.places.isNotEmpty) {
      _controller.fitCamera(_fit());
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  static bool _sameList(List<String> a, List<String> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i] != b[i]) return false;
    }
    return true;
  }

  CameraFit _fit() {
    final points = [for (final place in widget.places) _latLng(place.location)];
    return CameraFit.coordinates(
      coordinates: points,
      padding: EdgeInsets.fromLTRB(48, 72, 48, 48 + widget.bottomPadding),
      maxZoom: 16,
    );
  }

  @override
  Widget build(BuildContext context) {
    final tilesEnabled = ref.watch(mapTilesEnabledProvider);
    final colors = Theme.of(context).colorScheme;
    final places = widget.places;
    final selectedIndex = places.indexWhere((place) => place.id == widget.selectedPlaceId);
    // Le marqueur sélectionné est dessiné en dernier, au-dessus des autres.
    final order = [
      for (var i = 0; i < places.length; i++)
        if (i != selectedIndex) i,
      if (selectedIndex >= 0) selectedIndex,
    ];

    return FlutterMap(
      mapController: _controller,
      options: MapOptions(
        // Un lieu sélectionné dès l'ouverture (« Voir sur la carte ») est centré ;
        // sinon la carte cadre tous les lieux.
        initialCenter: selectedIndex >= 0
            ? _latLng(places[selectedIndex].location)
            : _latLng(marrakechCenter),
        initialZoom: selectedIndex >= 0 ? 16 : 14,
        initialCameraFit: selectedIndex < 0 && places.length >= 2 ? _fit() : null,
        minZoom: 11,
        maxZoom: 18,
        backgroundColor: AppColors.beige,
        cameraConstraint: CameraConstraint.containCenter(bounds: _marrakechArea),
        interactionOptions: InteractionOptions(
          flags: widget.interactive
              ? InteractiveFlag.all & ~InteractiveFlag.rotate
              : InteractiveFlag.none,
        ),
        onMapReady: () => _ready = true,
      ),
      children: [
        if (tilesEnabled)
          TileLayer(
            urlTemplate: OsmTiles.urlTemplate,
            userAgentPackageName: OsmTiles.userAgentPackageName,
            maxNativeZoom: 19,
          ),
        if (widget.path.length >= 2)
          PolylineLayer(
            polylines: [
              Polyline(
                points: [for (final point in widget.path) _latLng(point)],
                strokeWidth: 4,
                color: colors.primary,
                borderStrokeWidth: 2,
                borderColor: Colors.white,
                pattern: StrokePattern.dashed(segments: const [12, 8]),
              ),
            ],
          ),
        MarkerLayer(
          markers: [
            for (final index in order)
              Marker(
                point: _latLng(places[index].location),
                width: 52,
                height: 52,
                child: _PlaceMarker(
                  place: places[index],
                  selected: index == selectedIndex,
                  number: widget.numbered ? index + 1 : null,
                  onTap: widget.onPlaceTap == null ? null : () => widget.onPlaceTap!(places[index]),
                ),
              ),
          ],
        ),
        Align(
          alignment: Alignment.bottomRight,
          child: Padding(
            padding: EdgeInsets.only(bottom: widget.bottomPadding),
            child: Container(
              margin: const EdgeInsets.all(6),
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.85),
                borderRadius: BorderRadius.circular(6),
              ),
              child: Text(
                tilesEnabled ? OsmTiles.attribution : 'Fond de carte désactivé',
                style: const TextStyle(fontSize: 10.5, color: AppColors.darkBrown),
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class _PlaceMarker extends StatelessWidget {
  const _PlaceMarker({required this.place, required this.selected, this.number, this.onTap});

  final Place place;
  final bool selected;
  final int? number;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final color = number == null ? place.category.color : Theme.of(context).colorScheme.primary;
    return Semantics(
      button: onTap != null,
      label: number == null ? place.name : 'Étape $number : ${place.name}',
      child: GestureDetector(
        key: ValueKey('marker-${place.id}'),
        onTap: onTap,
        child: Center(
          child: AnimatedScale(
            scale: selected ? 1.3 : 1,
            duration: const Duration(milliseconds: 220),
            curve: Curves.easeOutBack,
            child: Container(
              width: 34,
              height: 34,
              decoration: BoxDecoration(
                color: color,
                shape: BoxShape.circle,
                border: Border.all(color: Colors.white, width: selected ? 3 : 2),
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.25),
                    blurRadius: 6,
                    offset: const Offset(0, 2),
                  ),
                ],
              ),
              alignment: Alignment.center,
              child: number == null
                  ? Icon(place.category.icon, size: 18, color: Colors.white)
                  : Text(
                      '$number',
                      style: const TextStyle(
                        color: Colors.white,
                        fontWeight: FontWeight.w800,
                        fontSize: 14,
                      ),
                    ),
            ),
          ),
        ),
      ),
    );
  }
}
