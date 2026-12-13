import 'package:material_ui/material_ui.dart';

import '../../core/constants/app_strings.dart';
import '../../core/widgets/placeholder_view.dart';

/// Carte des lieux et du parcours (à venir).
class MapScreen extends StatelessWidget {
  const MapScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.mapTitle)),
      body: const PlaceholderView(icon: Icons.map_outlined, message: AppStrings.mapPlaceholder),
    );
  }
}
