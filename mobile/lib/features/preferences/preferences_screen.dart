import 'package:material_ui/material_ui.dart';

import '../../core/constants/app_strings.dart';
import '../../core/widgets/placeholder_view.dart';

/// Centres d'intérêt, budget et temps disponible (à venir).
class PreferencesScreen extends StatelessWidget {
  const PreferencesScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(AppStrings.preferencesTitle)),
      body: const PlaceholderView(icon: Icons.tune, message: AppStrings.preferencesPlaceholder),
    );
  }
}
