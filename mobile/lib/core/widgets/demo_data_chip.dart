import 'package:material_ui/material_ui.dart';

import '../constants/app_strings.dart';
import '../theme/app_colors.dart';

/// Pastille signalant que les lieux affichés viennent du catalogue local de
/// démonstration, et non de l'API (qui n'expose pas encore de lieux).
class DemoDataChip extends StatelessWidget {
  const DemoDataChip({super.key});

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: AppStrings.demoDataNotice,
      child: Container(
        key: const Key('demo-data-chip'),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.94),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: AppColors.ochre.withValues(alpha: 0.5)),
        ),
        child: const Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.science_outlined, size: 15, color: AppColors.ochre),
            SizedBox(width: 6),
            Text(
              AppStrings.demoDataShort,
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                color: AppColors.darkBrown,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
