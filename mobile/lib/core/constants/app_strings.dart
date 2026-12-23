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

  // Accueil (MVP).
  static const homeLocation = 'Marrakech, Maroc';
  static const homeGreeting = 'Où allons-nous aujourd’hui ?';
  static const searchHint = 'Rechercher un lieu, un souk, un musée…';
  static const homeBannerTitle = 'La ville ocre vous attend';
  static const homeBannerSubtitle = 'Palais, jardins et souks à découvrir sur la carte.';
  static const homeBannerAction = 'Explorer la carte';
  static const homeCategories = 'Catégories';
  static const homeDiscover = 'Découvrez Marrakech';
  static const homeDiscoverSubtitle = 'Plusieurs façons de vivre la ville';
  static const homePopular = 'Lieux populaires';
  static const homePopularSubtitle = 'Les lieux les plus documentés · OpenStreetMap';
  static const seeAll = 'Tout voir';
  static const homeServiceStatus = 'État du service';
  static const homeServiceStatusSubtitle =
      'Vérification réelle de l’API. Lieux, recommandations et itinéraires viennent du backend.';
  static const demoDataShort = 'Données OpenStreetMap';

  // Données.
  static const demoDataNotice =
      'Catalogue OpenStreetMap enrichi : coûts et durées souvent estimés, horaires à vérifier '
      'sur place.';
  static const placesError = 'Impossible de charger les lieux';
  static const placesErrorMessage = 'Le catalogue n’a pas pu être lu. Réessayez dans un instant.';
  static const retry = 'Réessayer';
  static const loading = 'Chargement…';

  // Explorer.
  static const allCategories = 'Tous';
  static const showList = 'Liste';
  static const showMap = 'Carte';
  static const noResults = 'Aucun lieu trouvé';
  static const noResultsMessage = 'Aucun lieu ne correspond à ces critères.';
  static const resetFilters = 'Réinitialiser les filtres';
  static const openPlace = 'Voir la fiche';
  static String resultsCount(int count) => count <= 1 ? '$count lieu' : '$count lieux';

  // Détail d'un lieu.
  static const placeNotFound = 'Lieu introuvable';
  static const placeNotFoundMessage = 'Ce lieu n’existe pas dans le catalogue.';
  static const backToExplore = 'Retour à l’exploration';
  static const aboutPlace = 'À propos';
  static const noDescription = 'Description non disponible pour ce lieu.';
  static const practicalInfo = 'Informations pratiques';
  static const address = 'Adresse';
  static const noAddress = 'Adresse non renseignée';
  static const price = 'Tarif';
  static const noPrice = 'Tarif non renseigné';
  static const paidUnknownPrice = 'Payant — tarif non renseigné';
  static const paidUnknownNote =
      'OpenStreetMap indique une entrée payante (fee=yes), sans montant.';
  static const estimatedDuration = 'Durée de visite estimée';
  static const openingHours = 'Horaires';
  static const noOpeningHours = 'Horaires non renseignés : renseignez-vous sur place.';
  static const osmHoursNote = 'Horaires OpenStreetMap, susceptibles d’avoir changé.';
  static const assumedHoursNote = 'Horaires inconnus — simple hypothèse, non confirmée.';
  static const missingInfo = 'Information manquante';
  static const phone = 'Téléphone';
  static const website = 'Site web';
  static const cuisine = 'Cuisine';
  static const showOnMap = 'Voir sur la carte';
  static const addToItinerary = 'Ajouter à mon itinéraire';
  static const removeFromItinerary = 'Retirer de mon itinéraire';
  static const addedToItinerary = 'Ajouté à votre itinéraire';
  static const removedFromItinerary = 'Retiré de votre itinéraire';
  static const viewItinerary = 'Voir';

  // Préférences et recommandations.
  static const favoriteCategories = 'Catégories préférées';
  static const favoriteCategoriesHint = 'Aucune sélection : toutes les catégories.';
  static const budget = 'Budget';
  static const availableTime = 'Temps disponible';
  static const visitPreferences = 'Préférences de visite';
  static const pace = 'Rythme';
  static const preferPopular = 'Privilégier les incontournables';
  static const knownHoursOnly = 'Seulement les horaires connus';
  static const knownHoursOnlyHint =
      'Écarte les lieux dont les horaires ne viennent pas d’OpenStreetMap.';
  static const generateRecommendations = 'Générer mes recommandations';
  static const savePreferences = 'Enregistrer et voir les recommandations';
  static const resetPreferences = 'Réinitialiser';
  static const simulatedNotice =
      'Recommandations simulées localement : le service de recommandation du backend '
      'n’est pas encore disponible.';
  static const recommendationsReady = 'Vos recommandations';
  static const recommendationsIntro =
      'Indiquez vos envies : nous proposons des lieux adaptés à votre budget et à votre temps.';
  static const noRecommendations = 'Aucune recommandation';
  static const noRecommendationsMessage =
      'Aucun lieu ne tient dans ce budget et ce temps. Augmentez-les ou élargissez les catégories.';
  static const recommendationsError = 'La génération a échoué';
  static const addAllToItinerary = 'Tout ajouter à l’itinéraire';
  static const addedAllToItinerary = 'Recommandations ajoutées à votre itinéraire';

  // Itinéraire.
  static const itineraryEmpty = 'Votre itinéraire est vide';
  static const itineraryEmptyMessage =
      'Ajoutez des lieux depuis leur fiche ou depuis vos recommandations.';
  static const exploreAction = 'Explorer les lieux';
  static const recommendationsAction = 'Obtenir des recommandations';
  static const visitOrder = 'Ordre de visite';
  static const visitOrderHint = 'Maintenez et faites glisser pour réordonner.';
  static const recalculateOrder = 'Calculer l’itinéraire optimisé';
  static const clearItinerary = 'Vider l’itinéraire';
  static const clearItineraryConfirm = 'Retirer tous les lieux de votre itinéraire ?';
  static const cancel = 'Annuler';
  static const clear = 'Vider';
  static const totalCost = 'Coût total estimé';
  static const totalDuration = 'Durée totale estimée';
  static const orderUpdated = 'Ordre recalculé';
  static const orderUnchanged = 'L’ordre actuel est déjà le meilleur selon cette estimation.';
  static const straightLineNotice =
      'Tracé à vol d’oiseau et temps de marche approximatif : touchez « Calculer '
      'l’itinéraire » pour obtenir les trajets à pied réels (OSRM).';
  static String stopsCount(int count) => count <= 1 ? '$count étape' : '$count étapes';
  static String missingValues(int count) => count == 1
      ? '1 valeur non renseignée exclue du total'
      : '$count valeurs non renseignées exclues du total';

  // Carte.
  static const mapItineraryLegend = 'Parcours de mon itinéraire (à vol d’oiseau)';

  // Navigation inconnue.
  static const notFoundTitle = 'Page introuvable';
  static const notFoundMessage = 'Cette page n’existe pas.';
  static const backHome = 'Retour à l’accueil';
}
