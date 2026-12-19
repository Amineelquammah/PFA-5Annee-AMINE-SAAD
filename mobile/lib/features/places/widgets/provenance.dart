import 'package:material_ui/material_ui.dart';

import '../../../core/theme/app_colors.dart';
import '../../../core/utils/formatters.dart';
import '../../../data/models/sourced_value.dart';

/// Textes affichés selon la provenance d'une valeur (règles de l'ADR 006, D6).
abstract final class ProvenanceText {
  /// Libellé court de l'origine.
  static String origin(ValueOrigin origin) => switch (origin) {
    ValueOrigin.osm => 'OSM',
    ValueOrigin.estimated => 'Estimation',
    ValueOrigin.assumed => 'Hypothèse',
    ValueOrigin.manual => 'Vérifié',
  };

  /// « 100 MAD », « ≈ 100 MAD », « Gratuit (estimé) » ou « Non renseigné ».
  static String cost(SourcedValue<int>? cost) {
    if (cost == null) return 'Non renseigné';
    if (cost.isFactual) return Formatters.cost(cost.value);
    return cost.value == 0 ? 'Gratuit (estimé)' : '≈ ${Formatters.cost(cost.value)}';
  }

  /// « 45 min » ou « ≈ 45 min » ou « Non renseignée ».
  static String duration(SourcedValue<int>? duration) {
    if (duration == null) return 'Non renseignée';
    final text = Formatters.duration(duration.value);
    return duration.isFactual ? text : '≈ $text';
  }

  /// Explication affichée sous une valeur.
  static String explanation(SourcedValue<Object?> value) => switch (value.origin) {
    ValueOrigin.osm => 'Donnée OpenStreetMap${_basis(value.basis)}',
    ValueOrigin.estimated => 'Estimation, pas un prix ni une durée officiels${_basis(value.basis)}',
    ValueOrigin.assumed => 'Hypothèse${_basis(value.basis)}',
    ValueOrigin.manual => 'Vérifiée manuellement${_basis(value.basis)}',
  };

  static String _basis(String? basis) => basis == null ? '' : ' · $basis';
}

/// Pastille indiquant si une valeur est réelle ou estimée.
class ProvenanceBadge extends StatelessWidget {
  const ProvenanceBadge(this.origin, {super.key});

  final ValueOrigin origin;

  @override
  Widget build(BuildContext context) {
    final factual = origin == ValueOrigin.osm || origin == ValueOrigin.manual;
    final color = factual ? AppColors.garden : AppColors.ochre;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(factual ? Icons.verified_outlined : Icons.auto_graph, size: 13, color: color),
          const SizedBox(width: 4),
          Text(
            ProvenanceText.origin(origin),
            style: TextStyle(color: color, fontSize: 11.5, fontWeight: FontWeight.w700),
          ),
        ],
      ),
    );
  }
}
