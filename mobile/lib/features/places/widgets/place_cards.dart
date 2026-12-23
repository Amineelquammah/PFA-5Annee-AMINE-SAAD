import 'package:material_ui/material_ui.dart';

import '../../../core/theme/app_theme.dart';
import '../../../data/models/place.dart';
import 'category_style.dart';
import 'place_illustration.dart';
import 'provenance.dart';

/// Pastille de catégorie (icône + libellé).
class CategoryPill extends StatelessWidget {
  const CategoryPill(this.category, {this.onImage = false, super.key});

  final PlaceCategory category;

  /// Variante claire, posée sur une illustration.
  final bool onImage;

  @override
  Widget build(BuildContext context) {
    final foreground = onImage ? category.color : Colors.white;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: onImage ? Colors.white.withValues(alpha: 0.92) : category.color,
        borderRadius: BorderRadius.circular(10),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(category.icon, size: 14, color: foreground),
          const SizedBox(width: 5),
          Text(
            category.label,
            style: TextStyle(color: foreground, fontSize: 12, fontWeight: FontWeight.w700),
          ),
        ],
      ),
    );
  }
}

/// Coût et durée d'un lieu sur une ligne, avec le signe ≈ pour les estimations.
class PlaceFacts extends StatelessWidget {
  const PlaceFacts(this.place, {super.key});

  final Place place;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final style = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);
    final iconColor = theme.colorScheme.onSurfaceVariant;
    return Wrap(
      spacing: 12,
      runSpacing: 4,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.schedule, size: 14, color: iconColor),
            const SizedBox(width: 4),
            Flexible(
              child: Text(
                ProvenanceText.duration(place.visitDuration),
                style: style,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
        Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.payments_outlined, size: 14, color: iconColor),
            const SizedBox(width: 4),
            Flexible(
              child: Text(
                ProvenanceText.price(place),
                style: style,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
      ],
    );
  }
}

/// Carte verticale pour les carrousels horizontaux (lieux populaires).
class PlaceCarouselCard extends StatelessWidget {
  const PlaceCarouselCard({required this.place, required this.onTap, this.width = 230, super.key});

  final Place place;
  final VoidCallback onTap;
  final double width;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SizedBox(
      width: width,
      child: Card(
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                height: 150,
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    PlaceIllustration.forPlace(place),
                    Positioned(
                      left: 10,
                      top: 10,
                      child: CategoryPill(place.category, onImage: true),
                    ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(14, 12, 14, 14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      place.name,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleMedium,
                    ),
                    const SizedBox(height: 6),
                    PlaceFacts(place),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Carte horizontale pour les listes (Explorer, recommandations).
class PlaceListCard extends StatelessWidget {
  const PlaceListCard({required this.place, required this.onTap, this.trailing, super.key});

  final Place place;
  final VoidCallback onTap;

  /// Action supplémentaire (ajout à l'itinéraire…) ; un chevron sinon.
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(10),
          child: Row(
            children: [
              SizedBox.square(
                dimension: 84,
                child: PlaceIllustration.forPlace(
                  place,
                  borderRadius: BorderRadius.circular(AppTheme.controlRadius),
                ),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      place.category.label.toUpperCase(),
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: place.category.color,
                        fontWeight: FontWeight.w800,
                        letterSpacing: 0.8,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      place.name,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleMedium,
                    ),
                    const SizedBox(height: 6),
                    PlaceFacts(place),
                  ],
                ),
              ),
              trailing ?? Icon(Icons.chevron_right, color: theme.colorScheme.onSurfaceVariant),
            ],
          ),
        ),
      ),
    );
  }
}
