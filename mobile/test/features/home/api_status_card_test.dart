import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/core/constants/app_strings.dart';
import 'package:marrakech_tourisme/data/api/api_exception.dart';
import 'package:marrakech_tourisme/data/models/health_status.dart';
import 'package:marrakech_tourisme/data/repositories/health_repository.dart';
import 'package:marrakech_tourisme/features/home/widgets/api_status_card.dart';
import 'package:material_ui/material_ui.dart';

import '../../helpers/fakes.dart';

const _checking = Key('api-status-checking');
const _available = Key('api-status-available');
const _unavailable = Key('api-status-unavailable');

Future<void> _pumpCard(WidgetTester tester, FakeHealthRepository repository) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [healthRepositoryProvider.overrideWith((ref) => repository)],
      child: const MaterialApp(home: Scaffold(body: ApiStatusCard())),
    ),
  );
}

Finder get _retryButton => find.widgetWithText(OutlinedButton, AppStrings.apiRetry);
Finder get _recheckButton => find.widgetWithText(OutlinedButton, AppStrings.apiRecheck);

void main() {
  testWidgets('vérification en cours : indicateur, bouton désactivé, rien d’annoncé', (
    tester,
  ) async {
    final pending = Completer<HealthStatus>();
    await _pumpCard(tester, FakeHealthRepository(() => pending.future));
    await tester.pump();

    expect(find.byKey(_checking), findsOneWidget);
    expect(find.text(AppStrings.apiChecking), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.byKey(_available), findsNothing);
    expect(find.byKey(_unavailable), findsNothing);
    expect(tester.widget<OutlinedButton>(_retryButton).onPressed, isNull);
  });

  testWidgets('réponse valide : API disponible avec version et environnement', (tester) async {
    await _pumpCard(tester, FakeHealthRepository.healthy());
    await tester.pumpAndSettle();

    expect(find.byKey(_available), findsOneWidget);
    expect(find.text(AppStrings.apiAvailable), findsOneWidget);
    expect(find.text(AppStrings.apiAvailableDetail('0.1.0', 'dev')), findsOneWidget);
    expect(tester.widget<OutlinedButton>(_recheckButton).onPressed, isNotNull);
    expect(_retryButton, findsNothing);
  });

  testWidgets('serveur inaccessible : API indisponible avec l’adresse interrogée', (tester) async {
    await _pumpCard(
      tester,
      FakeHealthRepository(() async => throw const NetworkException('Serveur injoignable')),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(_unavailable), findsOneWidget);
    expect(find.text(AppStrings.apiUnavailable), findsOneWidget);
    expect(find.text(AppStrings.apiUnreachable('http://10.0.2.2:8001')), findsOneWidget);
    expect(find.byKey(_available), findsNothing);
  });

  testWidgets('erreur HTTP : API indisponible avec le code reçu', (tester) async {
    await _pumpCard(
      tester,
      FakeHealthRepository(() async => throw const HttpStatusException(500, 'erreur')),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(_unavailable), findsOneWidget);
    expect(find.text(AppStrings.apiHttpError(500)), findsOneWidget);
  });

  testWidgets('réponse invalide : API indisponible', (tester) async {
    await _pumpCard(
      tester,
      FakeHealthRepository(() async => throw const InvalidResponseException('format')),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(_unavailable), findsOneWidget);
    expect(find.text(AppStrings.apiInvalidResponse), findsOneWidget);
  });

  testWidgets('backend dégradé (503) : API indisponible, composant en erreur nommé', (
    tester,
  ) async {
    await _pumpCard(tester, FakeHealthRepository(() async => degradedStatus));
    await tester.pumpAndSettle();

    expect(find.byKey(_unavailable), findsOneWidget);
    expect(find.text(AppStrings.apiDegraded('database')), findsOneWidget);
    expect(find.byKey(_available), findsNothing);
  });

  testWidgets('réessayer relance la vérification et affiche le nouveau résultat', (tester) async {
    final repository = FakeHealthRepository(
      () async => throw const NetworkException('Serveur injoignable'),
    );
    await _pumpCard(tester, repository);
    await tester.pumpAndSettle();
    expect(find.byKey(_unavailable), findsOneWidget);
    expect(repository.calls, 1);

    final pending = Completer<HealthStatus>();
    repository.onFetch = () => pending.future;
    await tester.tap(_retryButton);
    await tester.pump();

    // L'ancien résultat est masqué pendant la nouvelle vérification.
    expect(repository.calls, 2);
    expect(find.byKey(_checking), findsOneWidget);
    expect(find.byKey(_unavailable), findsNothing);

    pending.complete(healthyStatus);
    await tester.pumpAndSettle();
    expect(find.byKey(_available), findsOneWidget);
  });

  testWidgets('API disponible puis coupée : indisponible, sans reprendre l’ancien résultat', (
    tester,
  ) async {
    final repository = FakeHealthRepository.healthy();
    await _pumpCard(tester, repository);
    await tester.pumpAndSettle();
    expect(find.byKey(_available), findsOneWidget);

    repository.onFetch = () async => throw const NetworkException('Serveur injoignable');
    await tester.tap(_recheckButton);
    await tester.pumpAndSettle();

    expect(find.byKey(_unavailable), findsOneWidget);
    expect(find.byKey(_available), findsNothing);
    expect(_retryButton, findsOneWidget);
    expect(_recheckButton, findsNothing);
  });
}
