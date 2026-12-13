import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:marrakech_tourisme/core/config/app_config.dart';

/// Vérifie la cohérence entre la règle Android (debug) et le contrôle Dart.
void main() {
  const debugConfig = 'android/app/src/debug/res/xml/network_security_config.xml';
  const debugManifest = 'android/app/src/debug/AndroidManifest.xml';
  const mainManifest = 'android/app/src/main/AndroidManifest.xml';

  test('le HTTP est interdit par défaut et autorisé pour les mêmes hôtes que AppConfig', () {
    final xml = File(debugConfig).readAsStringSync();

    expect(xml, contains('<base-config cleartextTrafficPermitted="false"'));
    final domains = RegExp(r'<domain[^>]*>([^<]+)</domain>')
        .allMatches(xml)
        .map((m) => m.group(1)!.trim())
        .toSet();
    expect(domains, AppConfig.cleartextHosts);
  });

  test('la règle est déclarée dans le manifeste debug et absente du manifeste principal', () {
    expect(
      File(debugManifest).readAsStringSync(),
      contains('android:networkSecurityConfig="@xml/network_security_config"'),
    );
    final main = File(mainManifest).readAsStringSync();
    expect(main, isNot(contains('networkSecurityConfig')));
    expect(main, isNot(contains('usesCleartextTraffic')));
  });
}
