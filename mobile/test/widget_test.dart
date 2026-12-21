import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/app/app.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/data/repositories/health_repository.dart';
import 'package:marrakech_tourisme/data/repositories/place_repository.dart';
import 'package:marrakech_tourisme/features/home/home_screen.dart';
import 'package:marrakech_tourisme/features/home/widgets/api_status_card.dart';
import 'package:material_ui/material_ui.dart';

import 'helpers/fakes.dart';

void main() {
  testWidgets("l'application démarre sur l'accueil avec le vrai routeur", (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          healthRepositoryProvider.overrideWith((ref) => FakeHealthRepository.healthy()),
          placeRepositoryProvider.overrideWith((ref) => const LocalPlaceRepository()),
        ],
        child: const MarrakechTourismeApp(),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byType(HomeScreen), findsOneWidget);
    expect(find.text(AppStrings.homeWelcome), findsOneWidget);
    // La carte d'état de l'API reste sur l'accueil, en bas de la page.
    await tester.scrollUntilVisible(
      find.byType(ApiStatusCard),
      300,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.byType(ApiStatusCard), findsOneWidget);
    expect(find.byType(NavigationBar), findsOneWidget);

    final app = tester.widget<MaterialApp>(find.byType(MaterialApp));
    expect(app.title, AppStrings.appTitle);
    expect(app.debugShowCheckedModeBanner, isFalse);
  });
}
