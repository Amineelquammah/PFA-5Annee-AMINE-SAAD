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

L'accueil affiche aussi l'état de l'API (`GET /health`) : vérification en cours,
disponible (réponse 200 valide, base de données opérationnelle) ou
indisponible (serveur injoignable, erreur HTTP, réponse invalide ou backend
dégradé), avec un bouton pour relancer la vérification.

## Interface MVP (données locales)

Seul `GET /health` existe côté backend : les écrans fonctionnent sur un
**catalogue local de démonstration** (`lib/data/local/marrakech_places.dart`,
20 lieux réels de Marrakech). Noms et coordonnées sont réels ; coûts, durées et
horaires sont **indicatifs, non vérifiés** : ils sont donc tous marqués
`estimated` (coûts, durées) ou `assumed` (horaires), selon le modèle de
provenance du backend (ADR 006, D6). Les pastilles « OSM » et « Vérifié »
n'apparaîtront qu'avec les données de l'API. Les cartes et l'accueil affichent
la mention « Données de démonstration ».

| Écran | Contenu |
|---|---|
| Accueil | en-tête, recherche, bannière, catégories, « Découvrez Marrakech », lieux populaires, état de l'API |
| Explorer | carte OSM interactive ou liste, filtres par catégorie, recherche, aperçu puis fiche |
| Détail | illustration, catégorie, description, adresse, coût, durée, horaires, ajout à l'itinéraire |
| Pour vous | préférences (catégories, budget, temps, rythme) et recommandations **simulées localement** |
| Itinéraire | étapes réordonnables, tracé, coût et durée totaux estimés, recalcul de l'ordre |
| Carte | tous les lieux et le parcours de l'itinéraire |

Règles d'affichage : une estimation porte « ≈ » et la pastille « Estimation » ;
une valeur OSM la pastille « OSM » ; des horaires supposés sont préfixés
« Hypothèse » et jamais présentés comme confirmés ; une information absente est
signalée (« Non renseigné », « Description non disponible… »).

Points d'extension (implémentations actuelles entre parenthèses) :

- `PlaceRepository` (`LocalPlaceRepository`) → futur dépôt fondé sur `ApiClient` ;
- `RecommendationService` (`LocalRecommendationService`, simulation) → futur service API ;
- `RouteOptimizer` (`StraightLineOrderOptimizer` : plus proche voisin **à vol
  d'oiseau**, provisoire) → plus proche voisin + 2-opt du backend ;
- `RouteGeometryProvider` (`StraightLineGeometry` : segments droits, marche
  estimée à 4,5 km/h × 1,3 de détour) → géométrie OSRM fournie par le backend.

Aucun calcul OSRM n'est effectué par l'application.

### Carte et tuiles OpenStreetMap

`flutter_map` affiche les tuiles de `tile.openstreetmap.org`, sans clé API.
Ce service communautaire est soumis à la
[politique d'usage des tuiles de l'OSMF](https://operations.osmfoundation.org/policies/tiles/) :
attribution visible (« © Contributeurs OpenStreetMap », affichée sur chaque
carte), User-Agent identifiant l'application (`ma.pfa.tourisme.marrakech_tourisme`),
pas de téléchargement massif ni de mode hors ligne, aucune garantie de
disponibilité. Il convient au développement et à la démonstration ; une
diffusion publique demandera un fournisseur de tuiles dédié ou un serveur de
tuiles propre (`OsmTiles` dans `lib/features/map/widgets/marrakech_map.dart`).
Sans réseau, la carte affiche un fond uni et les marqueurs restent utilisables.

### Visuels

Aucune photo n'est embarquée : faute de licence vérifiée, les visuels sont des
illustrations dessinées localement (`PlaceIllustration`, mention
« Illustration » sur la fiche). Ce widget est l'unique point à remplacer pour
ajouter des photos sous licence compatible, attribution comprise.

## Architecture

```
lib/
  main.dart          point d'entrée (ProviderScope)
  app/               racine de l'application, routeur go_router, barre de navigation
  core/              configuration (URL de l'API), constantes, thème Material 3, widgets partagés
  data/
    api/             client HTTP (Dio) et erreurs ApiException
    local/           catalogue local de démonstration
    models/          modèles (HealthStatus, Place, SourcedValue, UserPreferences…)
    repositories/    accès aux données par domaine (HealthRepository, PlaceRepository…)
    services/        recommandations simulées, ordre de visite, tracé, distances
  features/
    places/          état partagé du catalogue et widgets de lieu (cartes, illustrations, provenance)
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
| `flutter_map` | carte interactive à tuiles OpenStreetMap, sans clé API ni SDK propriétaire |
| `latlong2` | type `LatLng` exigé par `flutter_map` (utilisé uniquement dans le widget de carte) |
