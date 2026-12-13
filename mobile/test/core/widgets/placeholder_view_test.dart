import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/core/widgets/placeholder_view.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets("affiche l'icône, la mention « bientôt disponible » et le message", (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: PlaceholderView(icon: Icons.map_outlined, message: 'Message prévu'),
        ),
      ),
    );

    expect(find.byIcon(Icons.map_outlined), findsOneWidget);
    expect(find.text(AppStrings.comingSoon), findsOneWidget);
    expect(find.text('Message prévu'), findsOneWidget);
  });
}
