# Marrakech Tourisme — application mobile

Application Flutter (Android) de recommandation touristique et d'optimisation
d'itinéraires à Marrakech. Elle consomme l'API FastAPI du dossier `backend/`.

## Prérequis

- Flutter 3.50 (stable), Dart 3.14
- SDK Android (API 37 testée) et un émulateur ou un téléphone

## Commandes

```bash
flutter pub get        # dépendances
flutter analyze        # analyse statique
flutter test           # tests unitaires et de widgets
dart format lib test   # formatage (largeur 100, voir analysis_options.yaml)
flutter run            # lancement sur l'appareil connecté
```

## Connexion à l'API

L'URL de l'API est définie dans `lib/core/config/app_config.dart` (seul endroit).
Par défaut : `http://10.0.2.2:8001`, la machine hôte vue depuis l'émulateur
Android, où tourne le backend Docker (`docker compose up -d` à la racine).

```bash
flutter run --dart-define=API_BASE_URL=https://api.example.org   # autre serveur
```

Règles de sécurité, vérifiées au démarrage (l'application s'arrête sinon) :

- HTTPS : toujours accepté ;
- HTTP non chiffré : uniquement vers `10.0.2.2`, et jamais en build release.

Côté Android, `android/app/src/debug/res/xml/network_security_config.xml`
(build debug uniquement) autorise le HTTP vers `10.0.2.2` seulement. Le client
HTTP de Dart n'applique pas cette configuration Android : c'est le contrôle de
`AppConfig` qui protège réellement l'application. Les deux listes doivent rester
identiques (vérifié par `test/core/config/network_security_config_test.dart`).

L'accueil affiche l'état de l'API (`GET /health`) : vérification en cours,
disponible (réponse 200 valide, base de données opérationnelle) ou
indisponible (serveur injoignable, erreur HTTP, réponse invalide ou backend
dégradé), avec un bouton pour relancer la vérification.

## Architecture

```
lib/
  main.dart          point d'entrée (ProviderScope)
  app/               racine de l'application, routeur go_router, barre de navigation
  core/              configuration (URL de l'API), constantes, thème Material 3, widgets partagés
  data/
    api/             client HTTP (Dio) et erreurs ApiException
    models/          modèles de réponse (HealthStatus…)
    repositories/    accès aux données par domaine (HealthRepository…)
  features/
    home/            accueil
    explore/         exploration et recherche des lieux
    place_details/   détail d'un lieu et horaires
    preferences/     centres d'intérêt, budget, temps disponible
    recommendations/ recommandations personnalisées
    itinerary/       sélection et ordre des visites
    map/             carte et parcours
test/                même organisation que lib/
```

Navigation (`lib/app/router.dart`) :

| Chemin | Écran | Remarque |
|---|---|---|
| `/` | Accueil | onglet |
| `/explore` | Explorer | onglet |
| `/explore/places/:placeId` | Détail d'un lieu | dans l'onglet Explorer |
| `/recommendations` | Recommandations | onglet « Pour vous » |
| `/itinerary` | Itinéraire | onglet |
| `/map` | Carte | onglet |
| `/preferences` | Préférences | plein écran, au-dessus des onglets |

Chaque onglet conserve sa propre pile de navigation ; un nouvel appui sur
l'onglet actif revient à sa racine. Une adresse inconnue affiche « Page
introuvable ».

## Dépendances

| Paquet | Rôle |
|---|---|
| `material_ui` | bibliothèque Material officielle de Flutter (paquet séparé depuis Flutter 3.47) |
| `flutter_riverpod` | gestion d'état et injection des dépendances, testable |
| `go_router` | navigation déclarative centralisée |
| `dio` | appels HTTP : délais, codes attendus, erreurs réseau typées |
