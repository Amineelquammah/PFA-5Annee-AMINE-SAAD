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

## Architecture

```
lib/
  main.dart          point d'entrée (ProviderScope)
  app/               racine de l'application, routeur go_router, barre de navigation
  core/              constantes, thème Material 3, widgets partagés
  data/              modèles, client API et repositories (à partir de l'étape suivante)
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
