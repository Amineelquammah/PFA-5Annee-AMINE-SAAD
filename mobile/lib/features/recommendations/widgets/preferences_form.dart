import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/constants/app_strings.dart';
import '../../../core/utils/formatters.dart';
import '../../../data/models/place.dart';
import '../../../data/models/user_preferences.dart';
import '../../places/widgets/category_style.dart';
import '../recommendations_providers.dart';

/// Formulaire des préférences, partagé par l'écran Préférences et l'onglet
/// « Pour vous » : catégories, budget, temps disponible et façon de visiter.
class PreferencesForm extends ConsumerWidget {
  const PreferencesForm({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final prefs = ref.watch(preferencesProvider);
    final controller = ref.read(preferencesProvider.notifier);
    final muted = theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Vos centres d’intérêt', style: theme.textTheme.titleMedium),
        const SizedBox(height: 4),
        Text(
          'Décrivez librement ce que vous aimez : l’IA rapproche votre texte des lieux.',
          style: muted,
        ),
        const SizedBox(height: 10),
        TextFormField(
          key: const Key('pref-interests'),
          initialValue: prefs.interests,
          maxLength: UserPreferences.maxInterestsLength,
          minLines: 1,
          maxLines: 3,
          textInputAction: TextInputAction.done,
          decoration: const InputDecoration(
            hintText: 'Ex. : art marocain, jardins calmes, cuisine traditionnelle',
            prefixIcon: Icon(Icons.edit_note),
            counterText: '',
          ),
          onChanged: controller.setInterests,
        ),
        const SizedBox(height: 20),
        Text(AppStrings.favoriteCategories, style: theme.textTheme.titleMedium),
        const SizedBox(height: 4),
        Text(AppStrings.favoriteCategoriesHint, style: muted),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final category in PlaceCategory.values)
              FilterChip(
                key: ValueKey('pref-${category.name}'),
                selected: prefs.categories.contains(category),
                showCheckmark: false,
                avatar: Icon(
                  category.icon,
                  size: 18,
                  color: prefs.categories.contains(category)
                      ? theme.colorScheme.onPrimary
                      : category.color,
                ),
                label: Text(category.pluralLabel),
                labelStyle: TextStyle(
                  fontWeight: FontWeight.w700,
                  color: prefs.categories.contains(category)
                      ? theme.colorScheme.onPrimary
                      : theme.colorScheme.onSurface,
                ),
                onSelected: (_) => controller.toggleCategory(category),
              ),
          ],
        ),
        const SizedBox(height: 24),
        _SliderField(
          title: AppStrings.budget,
          valueLabel: prefs.budgetMad == 0 ? 'Gratuit uniquement' : '${prefs.budgetMad} MAD',
          value: prefs.budgetMad.toDouble(),
          min: 0,
          max: UserPreferences.maxBudgetMad.toDouble(),
          divisions: UserPreferences.maxBudgetMad ~/ 50,
          onChanged: (value) => controller.setBudget(value.round()),
        ),
        const SizedBox(height: 12),
        _SliderField(
          title: AppStrings.availableTime,
          valueLabel: Formatters.duration(prefs.availableMinutes),
          value: prefs.availableMinutes.toDouble(),
          min: UserPreferences.minAvailableMinutes.toDouble(),
          max: UserPreferences.maxAvailableMinutes.toDouble(),
          divisions:
              (UserPreferences.maxAvailableMinutes - UserPreferences.minAvailableMinutes) ~/ 30,
          onChanged: (value) => controller.setAvailableMinutes(value.round()),
        ),
        const SizedBox(height: 20),
        Text(AppStrings.visitPreferences, style: theme.textTheme.titleMedium),
        const SizedBox(height: 10),
        Text(AppStrings.pace, style: muted),
        const SizedBox(height: 6),
        SizedBox(
          width: double.infinity,
          child: SegmentedButton<VisitPace>(
            showSelectedIcon: false,
            segments: [
              for (final pace in VisitPace.values)
                ButtonSegment(value: pace, label: Text(pace.label)),
            ],
            selected: {prefs.pace},
            onSelectionChanged: (value) => controller.setPace(value.first),
          ),
        ),
        const SizedBox(height: 4),
        Text(prefs.pace.hint, style: muted),
        const SizedBox(height: 8),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text(AppStrings.preferPopular),
          value: prefs.preferPopular,
          onChanged: controller.setPreferPopular,
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text(AppStrings.knownHoursOnly),
          subtitle: const Text(AppStrings.knownHoursOnlyHint),
          value: prefs.knownHoursOnly,
          onChanged: controller.setKnownHoursOnly,
        ),
      ],
    );
  }
}

class _SliderField extends StatelessWidget {
  const _SliderField({
    required this.title,
    required this.valueLabel,
    required this.value,
    required this.min,
    required this.max,
    required this.divisions,
    required this.onChanged,
  });

  final String title;
  final String valueLabel;
  final double value;
  final double min;
  final double max;
  final int divisions;
  final ValueChanged<double> onChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      children: [
        Row(
          children: [
            Expanded(child: Text(title, style: theme.textTheme.titleMedium)),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(
                color: theme.colorScheme.primary.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text(
                valueLabel,
                style: theme.textTheme.labelLarge?.copyWith(color: theme.colorScheme.primary),
              ),
            ),
          ],
        ),
        Slider(
          value: value,
          min: min,
          max: max,
          divisions: divisions,
          label: valueLabel,
          semanticFormatterCallback: (_) => valueLabel,
          onChanged: onChanged,
        ),
      ],
    );
  }
}
