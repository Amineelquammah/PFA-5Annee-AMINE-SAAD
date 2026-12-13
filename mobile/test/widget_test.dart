import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/app.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/features/home/home_screen.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets("l'application démarre sur l'accueil avec le vrai routeur", (tester) async {
    await tester.pumpWidget(const ProviderScope(child: MarrakechTourismeApp()));
    await tester.pumpAndSettle();

    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.text(AppStrings.homeWelcome), findsOneWidget);
    expect(find.byType(NavigationBar), findsOneWidget);

    final app = tester.widget<MaterialApp>(find.byType(MaterialApp));
    expect(app.title, AppStrings.appTitle);
    expect(app.debugShowCheckedModeBanner, isFalse);
  });
}
