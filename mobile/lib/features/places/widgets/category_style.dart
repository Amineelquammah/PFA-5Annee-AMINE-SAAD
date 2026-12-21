import 'package:material_ui/material_ui.dart';

import '../../../core/theme/app_colors.dart';
import '../../../data/models/place.dart';

/// Icône et couleurs associées à chaque catégorie de lieu.
extension CategoryStyle on PlaceCategory {
  IconData get icon => switch (this) {
    PlaceCategory.monument => Icons.mosque_outlined,
    PlaceCategory.museum => Icons.museum_outlined,
    PlaceCategory.garden => Icons.park_outlined,
    PlaceCategory.souk => Icons.storefront_outlined,
    PlaceCategory.restaurant => Icons.restaurant_outlined,
    PlaceCategory.cafe => Icons.local_cafe_outlined,
    PlaceCategory.hammam => Icons.spa_outlined,
    PlaceCategory.viewpoint => Icons.landscape_outlined,
    PlaceCategory.religious => Icons.account_balance_outlined,
  };

  /// Couleur principale (marqueurs, pastilles).
  Color get color => switch (this) {
    PlaceCategory.monument => AppColors.terracotta,
    PlaceCategory.museum => AppColors.majorelle,
    PlaceCategory.garden => AppColors.garden,
    PlaceCategory.souk => AppColors.ochre,
    PlaceCategory.restaurant => AppColors.terracottaDark,
    PlaceCategory.cafe => const Color(0xFF6B4A3A),
    PlaceCategory.hammam => const Color(0xFF2F7F86),
    PlaceCategory.viewpoint => const Color(0xFF8A5A9E),
    PlaceCategory.religious => const Color(0xFF3F6E4E),
  };

  /// Dégradé des illustrations (du haut vers le bas).
  List<Color> get gradient => switch (this) {
    PlaceCategory.monument => const [Color(0xFFE9A15F), AppColors.terracotta],
    PlaceCategory.museum => const [Color(0xFF8EA6D8), AppColors.majorelle],
    PlaceCategory.garden => const [Color(0xFFC9D6A3), AppColors.garden],
    PlaceCategory.souk => const [Color(0xFFF1C98A), AppColors.ochre],
    PlaceCategory.restaurant => const [Color(0xFFE7A777), AppColors.terracottaDark],
    PlaceCategory.cafe => const [Color(0xFFE6CBA0), Color(0xFF6B4A3A)],
    PlaceCategory.hammam => const [Color(0xFF9FD3D6), Color(0xFF2F7F86)],
    PlaceCategory.viewpoint => const [Color(0xFFD2B6E0), Color(0xFF8A5A9E)],
    PlaceCategory.religious => const [Color(0xFFB6D3B9), Color(0xFF3F6E4E)],
  };
}
