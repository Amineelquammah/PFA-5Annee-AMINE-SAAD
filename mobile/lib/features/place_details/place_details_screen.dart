import 'package:material_ui/material_ui.dart';

import '../../core/constants/app_strings.dart';
import '../../core/widgets/placeholder_view.dart';

/// Détail d'un lieu et de ses horaires (à venir).
class PlaceDetailsScreen extends StatelessWidget {
  const PlaceDetailsScreen({required this.placeId, super.key});

  /// Identifiant du lieu, tel qu'il apparaît dans l'adresse de navigation.
  final String placeId;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.placeDetailsTitle)),
      body: const PlaceholderView(
        icon: Icons.place_outlined,
        message: AppStrings.placeDetailsPlaceholder,
      ),
    );
  }
}
