import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/core/theme/app_colors.dart';
import 'package:marrakech_tourisme/core/theme/app_theme.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  test('le thème clair utilise Material 3 et la palette de Marrakech', () {
    final theme = AppTheme.light();

    expect(theme.useMaterial3, isTrue);
    expect(theme.colorScheme.brightness, Brightness.light);
    expect(AppTheme.seedColor, AppColors.terracotta);
    expect(theme.colorScheme.primary, AppColors.terracotta);
    expect(theme.colorScheme.secondary, AppColors.ochre);
    expect(theme.colorScheme.surface, AppColors.cream);
    expect(theme.scaffoldBackgroundColor, AppColors.cream);
    expect(theme.colorScheme.onSurface, AppColors.darkBrown);
  });

  test('le thème sombre est dérivé de la même couleur de base', () {
    final theme = AppTheme.dark();

    expect(theme.useMaterial3, isTrue);
    expect(theme.colorScheme.brightness, Brightness.dark);
    expect(
      theme.colorScheme.primary,
      ColorScheme.fromSeed(seedColor: AppTheme.seedColor, brightness: Brightness.dark).primary,
    );
  });
}
