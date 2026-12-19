import 'package:material_ui/material_ui.dart';

import 'app_colors.dart';

/// Thème Material 3 de l'application, clair et sombre.
///
/// Identité visuelle : fond crème, terracotta en couleur principale, ocre,
/// sable et brun foncé en couleurs secondaires, cartes très arrondies.
abstract final class AppTheme {
  /// Couleur de base : terre cuite, rappel des remparts de Marrakech.
  static const seedColor = AppColors.terracotta;

  /// Rayon des cartes et des grandes surfaces.
  static const cardRadius = 20.0;

  /// Rayon des champs, puces et boutons.
  static const controlRadius = 14.0;

  static ThemeData light() => _build(Brightness.light);

  static ThemeData dark() => _build(Brightness.dark);

  /// Schéma de couleurs : dérivé de [seedColor], avec la palette imposée en clair.
  static ColorScheme colorScheme(Brightness brightness) {
    if (brightness == Brightness.dark) {
      return ColorScheme.fromSeed(
        seedColor: seedColor,
        brightness: brightness,
        secondary: AppColors.ochre,
      );
    }
    return ColorScheme.fromSeed(
      seedColor: seedColor,
      primary: AppColors.terracotta,
      onPrimary: Colors.white,
      secondary: AppColors.ochre,
      onSecondary: Colors.white,
      tertiary: AppColors.garden,
      surface: AppColors.cream,
      onSurface: AppColors.darkBrown,
      onSurfaceVariant: AppColors.mutedBrown,
      surfaceContainerLowest: Colors.white,
      surfaceContainerLow: const Color(0xFFF8F1E6),
      surfaceContainer: AppColors.beige,
      surfaceContainerHigh: const Color(0xFFEDE0CC),
      surfaceContainerHighest: const Color(0xFFE7D7BF),
      outline: const Color(0xFFC9B49A),
      outlineVariant: const Color(0xFFE5D6C0),
    );
  }

  static ThemeData _build(Brightness brightness) {
    final colors = colorScheme(brightness);
    final base = ThemeData(useMaterial3: true, colorScheme: colors, brightness: brightness);
    final text = _textTheme(base.textTheme, colors);
    final controlShape = RoundedRectangleBorder(borderRadius: BorderRadius.circular(controlRadius));

    return base.copyWith(
      scaffoldBackgroundColor: colors.surface,
      textTheme: text,
      appBarTheme: AppBarTheme(
        centerTitle: false,
        backgroundColor: colors.surface,
        foregroundColor: colors.onSurface,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        titleTextStyle: text.titleLarge,
      ),
      cardTheme: CardThemeData(
        color: colors.surfaceContainerLowest,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(cardRadius),
          side: BorderSide(color: colors.outlineVariant),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size(48, 52),
          padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
          shape: controlShape,
          textStyle: text.labelLarge,
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(48, 48),
          shape: controlShape,
          side: BorderSide(color: colors.outline),
          textStyle: text.labelLarge,
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(shape: controlShape, textStyle: text.labelLarge),
      ),
      chipTheme: base.chipTheme.copyWith(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(controlRadius)),
        side: BorderSide(color: colors.outlineVariant),
        backgroundColor: colors.surfaceContainerLowest,
        selectedColor: colors.primary,
        secondarySelectedColor: colors.primary,
        checkmarkColor: colors.onPrimary,
        labelStyle: text.labelLarge?.copyWith(color: colors.onSurface),
        secondaryLabelStyle: text.labelLarge?.copyWith(color: colors.onPrimary),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: colors.surfaceContainerLowest,
        contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
        hintStyle: text.bodyLarge?.copyWith(color: colors.onSurfaceVariant),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(controlRadius),
          borderSide: BorderSide(color: colors.outlineVariant),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(controlRadius),
          borderSide: BorderSide(color: colors.outlineVariant),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(controlRadius),
          borderSide: BorderSide(color: colors.primary, width: 1.6),
        ),
      ),
      navigationBarTheme: NavigationBarThemeData(
        backgroundColor: colors.surfaceContainerLowest,
        surfaceTintColor: Colors.transparent,
        indicatorColor: colors.primary.withValues(alpha: 0.14),
        elevation: 0,
        height: 68,
        labelTextStyle: WidgetStateProperty.resolveWith(
          (states) => text.labelSmall?.copyWith(
            fontWeight: states.contains(WidgetState.selected) ? FontWeight.w700 : FontWeight.w500,
            color: states.contains(WidgetState.selected) ? colors.primary : colors.onSurfaceVariant,
          ),
        ),
        iconTheme: WidgetStateProperty.resolveWith(
          (states) => IconThemeData(
            color: states.contains(WidgetState.selected) ? colors.primary : colors.onSurfaceVariant,
          ),
        ),
      ),
      sliderTheme: base.sliderTheme.copyWith(
        activeTrackColor: colors.primary,
        thumbColor: colors.primary,
        inactiveTrackColor: colors.primary.withValues(alpha: 0.18),
      ),
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(controlRadius)),
      ),
      dividerTheme: DividerThemeData(color: colors.outlineVariant, space: 1),
    );
  }

  /// Typographie : police système (aucune police distante), graisses et
  /// interlignes retravaillés pour un rendu plus éditorial.
  static TextTheme _textTheme(TextTheme base, ColorScheme colors) {
    final themed = base.apply(bodyColor: colors.onSurface, displayColor: colors.onSurface);
    return themed.copyWith(
      headlineMedium: themed.headlineMedium?.copyWith(
        fontWeight: FontWeight.w800,
        letterSpacing: -0.6,
        height: 1.15,
      ),
      headlineSmall: themed.headlineSmall?.copyWith(
        fontWeight: FontWeight.w800,
        letterSpacing: -0.4,
      ),
      titleLarge: themed.titleLarge?.copyWith(fontWeight: FontWeight.w700, letterSpacing: -0.2),
      titleMedium: themed.titleMedium?.copyWith(fontWeight: FontWeight.w700),
      titleSmall: themed.titleSmall?.copyWith(fontWeight: FontWeight.w700),
      bodyLarge: themed.bodyLarge?.copyWith(height: 1.45),
      bodyMedium: themed.bodyMedium?.copyWith(height: 1.45),
      labelLarge: themed.labelLarge?.copyWith(fontWeight: FontWeight.w700, letterSpacing: 0.1),
    );
  }
}
