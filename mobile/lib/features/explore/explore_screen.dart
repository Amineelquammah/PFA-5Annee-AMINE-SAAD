import 'package:material_ui/material_ui.dart';

import '../../core/constants/app_strings.dart';
import '../../core/widgets/placeholder_view.dart';

/// Exploration, recherche et filtrage des lieux (à venir).
class ExploreScreen extends StatelessWidget {
  const ExploreScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.exploreTitle)),
      body: const PlaceholderView(
        icon: Icons.explore_outlined,
        message: AppStrings.explorePlaceholder,
      ),
    );
  }
}
