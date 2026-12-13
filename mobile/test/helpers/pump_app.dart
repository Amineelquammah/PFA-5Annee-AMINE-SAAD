import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:marrakech_tourisme/app/app.dart';
import 'package:marrakech_tourisme/app/router.dart';
import 'package:marrakech_tourisme/app/routes.dart';

/// Lance l'application complète à l'adresse [location] et renvoie son routeur.
Future<GoRouter> pumpApp(WidgetTester tester, {String location = AppRoutes.home}) async {
  final router = createRouter(initialLocation: location);
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [routerProvider.overrideWith((ref) => router)],
      child: const MarrakechTourismeApp(),
    ),
  );
  await tester.pumpAndSettle();
  return router;
}
