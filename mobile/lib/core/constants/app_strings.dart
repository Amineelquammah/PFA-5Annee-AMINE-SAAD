/// Textes de l'interface, regroupés pour faciliter une future traduction.
abstract final class AppStrings {
  static const appTitle = 'Marrakech Tourisme';

  // Onglets.
  static const homeTab = 'Accueil';
  static const exploreTab = 'Explorer';
  static const recommendationsTab = 'Pour vous';
  static const itineraryTab = 'Itinéraire';
  static const mapTab = 'Carte';

  // Titres des écrans.
  static const homeTitle = 'Marrakech Tourisme';
  static const exploreTitle = 'Explorer les lieux';
  static const placeDetailsTitle = 'Détail du lieu';
  static const preferencesTitle = 'Mes préférences';
  static const recommendationsTitle = 'Recommandations';
  static const itineraryTitle = 'Mon itinéraire';
  static const mapTitle = 'Carte';

  // Accueil.
  static const homeWelcome = 'Bienvenue à Marrakech';
  static const homeIntro =
      'Découvrez des lieux adaptés à vos centres d’intérêt, à votre budget '
      'et à votre temps, puis organisez vos visites dans le meilleur ordre.';
  static const homeSetPreferences = 'Définir mes préférences';

  // État de l'API (accueil).
  static const apiChecking = 'Vérification de l’API…';
  static const apiAvailable = 'API disponible';
  static const apiUnavailable = 'API indisponible';
  static const apiRetry = 'Réessayer';
  static const apiRecheck = 'Vérifier à nouveau';
  static String apiAvailableDetail(String version, String environment) =>
      'Version $version · environnement $environment';
  static String apiDegraded(String components) =>
      'Le serveur répond, mais un composant est en erreur : $components.';
  static String apiUnreachable(String url) =>
      'Serveur injoignable ($url). Vérifiez que le backend est démarré.';
  static String apiHttpError(int statusCode) => 'Réponse inattendue du serveur (HTTP $statusCode).';
  static const apiInvalidResponse = 'Réponse du serveur invalide.';
  static const apiUnexpectedError = 'Erreur inattendue lors de la vérification.';

  // Contenus provisoires des écrans vides.
  static const comingSoon = 'Bientôt disponible';
  static const explorePlaceholder =
      'Consultation, recherche et filtrage des lieux touristiques par catégorie.';
  static const placeDetailsPlaceholder = 'Informations détaillées et horaires d’ouverture du lieu.';
  static const preferencesPlaceholder = 'Centres d’intérêt, budget et temps disponible.';
  static const recommendationsPlaceholder =
      'Lieux classés selon vos préférences et vos contraintes.';
  static const itineraryPlaceholder = 'Sélection des lieux et optimisation de l’ordre des visites.';
  static const mapPlaceholder = 'Affichage des lieux et du parcours sur la carte.';

  // Navigation inconnue.
  static const notFoundTitle = 'Page introuvable';
  static const notFoundMessage = 'Cette page n’existe pas.';
  static const backHome = 'Retour à l’accueil';
}
