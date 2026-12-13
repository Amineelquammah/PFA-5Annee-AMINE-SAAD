import 'package:material_ui/material_ui.dart';

import '../../core/constants/app_strings.dart';
import '../../core/widgets/placeholder_view.dart';

/// Recommandations personnalisées (à venir).
class RecommendationsScreen extends StatelessWidget {
  const RecommendationsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.recommendationsTitle)),
      body: const PlaceholderView(
        icon: Icons.auto_awesome_outlined,
        message: AppStrings.recommendationsPlaceholder,
      ),
    );
  }
}
