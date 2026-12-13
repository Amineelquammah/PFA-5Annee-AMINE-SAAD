import 'package:material_ui/material_ui.dart';

import '../../core/constants/app_strings.dart';
import '../../core/widgets/placeholder_view.dart';

/// Création et optimisation de l'itinéraire (à venir).
class ItineraryScreen extends StatelessWidget {
  const ItineraryScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.itineraryTitle)),
      body: const PlaceholderView(
        icon: Icons.route_outlined,
        message: AppStrings.itineraryPlaceholder,
      ),
    );
  }
}
