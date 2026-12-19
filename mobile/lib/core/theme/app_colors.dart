import 'package:material_ui/material_ui.dart';

/// Palette de l'application, inspirée des couleurs de Marrakech.
abstract final class AppColors {
  /// Terre cuite des remparts : couleur principale.
  static const terracotta = Color(0xFFB5523B);

  /// Terre cuite foncée, pour les états pressés et les dégradés.
  static const terracottaDark = Color(0xFF8E3B28);

  /// Ocre des façades.
  static const ochre = Color(0xFFD08C3E);

  /// Sable du désert.
  static const sand = Color(0xFFE6CBA0);

  /// Brun foncé du bois de cèdre : textes principaux.
  static const darkBrown = Color(0xFF3E2A20);

  /// Brun moyen : textes secondaires.
  static const mutedBrown = Color(0xFF7A6253);

  /// Fond crème de l'application.
  static const cream = Color(0xFFFBF6EE);

  /// Beige clair des cartes et champs.
  static const beige = Color(0xFFF3E9DA);

  /// Vert des jardins (Majorelle, Ménara), pour la catégorie jardins.
  static const garden = Color(0xFF5E7F5A);

  /// Bleu Majorelle, utilisé avec parcimonie (catégorie musées).
  static const majorelle = Color(0xFF3A5BA0);
}
