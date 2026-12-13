import 'package:material_ui/material_ui.dart';

/// Thème Material 3 de l'application, clair et sombre.
abstract final class AppTheme {
  /// Couleur de base : terre cuite, rappel des remparts de Marrakech.
  static const seedColor = Color(0xFFB5523B);

  static ThemeData light() => _build(Brightness.light);

  static ThemeData dark() => _build(Brightness.dark);

  static ThemeData _build(Brightness brightness) {
    final colorScheme = ColorScheme.fromSeed(seedColor: seedColor, brightness: brightness);
    return ThemeData(
      useMaterial3: true,
      colorScheme: colorScheme,
      appBarTheme: AppBarTheme(
        centerTitle: false,
        backgroundColor: colorScheme.surface,
        foregroundColor: colorScheme.onSurface,
      ),
    );
  }
}
