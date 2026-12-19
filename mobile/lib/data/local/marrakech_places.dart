import '../models/place.dart';
import '../models/sourced_value.dart';

/// Catalogue local de démonstration : lieux réels de Marrakech.
///
/// Ces données servent uniquement à l'interface MVP, en attendant l'API du
/// catalogue (aucun endpoint n'existe encore, seul `/health` est disponible).
///
/// - Les noms et les coordonnées (approximatives, à quelques dizaines de mètres)
///   correspondent à des lieux réels.
/// - Les coûts, durées et horaires sont **indicatifs** et n'ont pas été vérifiés :
///   aucune valeur n'est donc marquée `osm` ou `manual`. Elles sont toutes
///   `estimated` (coûts, durées) ou `assumed` (horaires), au format du backend.
///   L'interface sait afficher une valeur réelle (pastille « OSM ») : elle le
///   fera avec les données de l'API, pas avec ce catalogue.
/// - Certaines informations sont volontairement absentes, comme dans les
///   données OSM réelles, pour exercer les états « information manquante ».
/// Justification commune des horaires de démonstration.
const _demoHours = 'horaires indicatifs de démonstration, non vérifiés';

const marrakechPlaces = <Place>[
  // Monuments.
  Place(
    id: 'koutoubia',
    name: 'Mosquée de la Koutoubia',
    category: PlaceCategory.monument,
    location: GeoPoint(31.62365, -7.99350),
    description:
        'Minaret almohade du XIIᵉ siècle, repère de toute la médina. '
        'L’intérieur de la mosquée est réservé aux fidèles ; les jardins voisins '
        'se parcourent librement.',
    address: 'Avenue Mohammed V, Médina',
    cost: SourcedValue(0, ValueOrigin.estimated, basis: 'abords et jardins en accès libre'),
    visitDuration: SourcedValue(30, ValueOrigin.estimated, basis: 'défaut : abords d’un monument'),
    isPopular: true,
  ),
  Place(
    id: 'jemaa-el-fna',
    name: 'Place Jemaa el-Fna',
    category: PlaceCategory.monument,
    location: GeoPoint(31.62585, -7.98915),
    description:
        'Cœur animé de la médina : conteurs, musiciens et étals se succèdent du '
        'matin jusqu’à tard le soir. Son ambiance est inscrite au patrimoine '
        'culturel immatériel de l’UNESCO.',
    address: 'Place Jemaa el-Fna, Médina',
    cost: SourcedValue(0, ValueOrigin.estimated, basis: 'accès libre supposé, non vérifié'),
    visitDuration: SourcedValue(60, ValueOrigin.estimated, basis: 'défaut de la catégorie place'),
    openingHours: OpeningHoursInfo(
      lines: ['Accès libre, 24 h/24'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
    isPopular: true,
  ),
  Place(
    id: 'palais-bahia',
    name: 'Palais de la Bahia',
    category: PlaceCategory.monument,
    location: GeoPoint(31.62160, -7.98320),
    description:
        'Palais de la fin du XIXᵉ siècle : cours plantées, plafonds de cèdre peint '
        'et zelliges illustrent l’art décoratif marocain.',
    address: 'Rue Riad Zitoun el Jdid, Médina',
    cost: SourcedValue(100, ValueOrigin.estimated, basis: 'défaut de la catégorie palais'),
    visitDuration: SourcedValue(75, ValueOrigin.estimated, basis: 'défaut de la catégorie palais'),
    openingHours: OpeningHoursInfo(
      lines: ['Tous les jours : 9 h – 17 h'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
    isPopular: true,
  ),
  Place(
    id: 'tombeaux-saadiens',
    name: 'Tombeaux saadiens',
    category: PlaceCategory.monument,
    location: GeoPoint(31.61700, -7.98870),
    description:
        'Nécropole de la dynastie saadienne (XVIᵉ siècle), redécouverte en 1917, '
        'célèbre pour sa salle aux douze colonnes.',
    address: 'Rue de la Kasbah, Kasbah',
    cost: SourcedValue(100, ValueOrigin.estimated, basis: 'défaut de la catégorie monument'),
    visitDuration: SourcedValue(
      45,
      ValueOrigin.estimated,
      basis: 'défaut de la catégorie monument',
    ),
    openingHours: OpeningHoursInfo(
      lines: ['Tous les jours : 9 h – 17 h'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
    isPopular: true,
  ),
  Place(
    id: 'palais-badi',
    name: 'Palais El Badi',
    category: PlaceCategory.monument,
    location: GeoPoint(31.61860, -7.98570),
    description:
        'Vestiges monumentaux d’un palais saadien de la fin du XVIᵉ siècle, avec '
        'de vastes bassins et une vue sur les toits depuis les remparts.',
    address: 'Ksibat Nhass, Médina',
    cost: SourcedValue(100, ValueOrigin.estimated, basis: 'défaut de la catégorie monument'),
    visitDuration: SourcedValue(60, ValueOrigin.estimated, basis: 'défaut de la catégorie palais'),
    openingHours: OpeningHoursInfo(
      lines: ['9 h – 18 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels de la catégorie monument',
    ),
  ),
  Place(
    id: 'medersa-ben-youssef',
    name: 'Médersa Ben Youssef',
    category: PlaceCategory.monument,
    location: GeoPoint(31.63195, -7.98630),
    description:
        'Ancienne école coranique du XVIᵉ siècle, l’une des plus grandes du '
        'Maghreb, organisée autour d’une cour et de son bassin.',
    address: 'Place Ben Youssef, Médina',
    cost: SourcedValue(50, ValueOrigin.estimated, basis: 'défaut de la catégorie monument'),
    visitDuration: SourcedValue(
      60,
      ValueOrigin.estimated,
      basis: 'défaut de la catégorie monument',
    ),
    openingHours: OpeningHoursInfo(
      lines: ['Tous les jours : 9 h – 18 h'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
    isPopular: true,
  ),

  // Musées.
  Place(
    id: 'musee-yves-saint-laurent',
    name: 'Musée Yves Saint Laurent Marrakech',
    category: PlaceCategory.museum,
    location: GeoPoint(31.64140, -8.00410),
    description:
        'Musée consacré à l’œuvre du couturier, voisin du jardin Majorelle, avec '
        'une salle d’exposition permanente et des expositions temporaires.',
    address: 'Rue Yves Saint Laurent, Guéliz',
    cost: SourcedValue(100, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
    visitDuration: SourcedValue(60, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
    openingHours: OpeningHoursInfo(
      lines: ['Lundi, mardi, jeudi – dimanche : 10 h – 18 h', 'Mercredi : fermé'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
  ),
  Place(
    id: 'musee-de-marrakech',
    name: 'Musée de Marrakech',
    category: PlaceCategory.museum,
    location: GeoPoint(31.63160, -7.98640),
    description:
        'Installé dans le palais Dar Menebhi, il présente des collections d’art '
        'marocain sous un grand patio couvert.',
    address: 'Place Ben Youssef, Médina',
    cost: SourcedValue(50, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
    visitDuration: SourcedValue(45, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
    openingHours: OpeningHoursInfo(
      lines: ['9 h – 18 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels de la catégorie musée',
    ),
  ),
  Place(
    id: 'maison-de-la-photographie',
    name: 'Maison de la Photographie',
    category: PlaceCategory.museum,
    location: GeoPoint(31.63260, -7.98580),
    description:
        'Collection de photographies anciennes du Maroc, avec une terrasse '
        'dominant la médina.',
    address: 'Rue Ahl Fès, Médina',
    cost: SourcedValue(50, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
    visitDuration: SourcedValue(45, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
  ),
  Place(
    id: 'dar-si-said',
    name: 'Musée Dar Si Saïd',
    category: PlaceCategory.museum,
    location: GeoPoint(31.62250, -7.98270),
    description: 'Demeure du XIXᵉ siècle consacrée aux arts du tissage et du tapis.',
    address: 'Derb Si Saïd, Médina',
    cost: SourcedValue(30, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
    visitDuration: SourcedValue(45, ValueOrigin.estimated, basis: 'défaut de la catégorie musée'),
    openingHours: OpeningHoursInfo(
      lines: ['9 h – 18 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels de la catégorie musée',
    ),
  ),

  // Jardins.
  Place(
    id: 'jardin-majorelle',
    name: 'Jardin Majorelle',
    category: PlaceCategory.garden,
    location: GeoPoint(31.64170, -8.00330),
    description:
        'Jardin botanique créé par le peintre Jacques Majorelle, célèbre pour son '
        'bleu intense, ses cactus et ses bassins.',
    address: 'Rue Yves Saint Laurent, Guéliz',
    cost: SourcedValue(170, ValueOrigin.estimated, basis: 'défaut de la catégorie jardin payant'),
    visitDuration: SourcedValue(75, ValueOrigin.estimated, basis: 'défaut de la catégorie jardin'),
    openingHours: OpeningHoursInfo(
      lines: ['Tous les jours : 8 h – 18 h'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
    isPopular: true,
  ),
  Place(
    id: 'jardin-secret',
    name: 'Le Jardin Secret',
    category: PlaceCategory.garden,
    location: GeoPoint(31.63040, -7.98880),
    description:
        'Riad restauré abritant un jardin islamique et un jardin exotique, au '
        'cœur de la médina.',
    address: 'Rue Mouassine, Médina',
    cost: SourcedValue(100, ValueOrigin.estimated, basis: 'défaut de la catégorie jardin payant'),
    visitDuration: SourcedValue(45, ValueOrigin.estimated, basis: 'défaut de la catégorie jardin'),
    openingHours: OpeningHoursInfo(
      lines: ['Tous les jours : 9 h 30 – 18 h'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
  ),
  Place(
    id: 'jardins-menara',
    name: 'Jardins de la Ménara',
    category: PlaceCategory.garden,
    location: GeoPoint(31.61320, -8.02180),
    description:
        'Vaste oliveraie entourant un bassin et son pavillon, avec l’Atlas en '
        'toile de fond par temps clair.',
    address: 'Avenue de la Ménara, Hivernage',
    cost: SourcedValue(0, ValueOrigin.estimated, basis: 'accès libre supposé, non vérifié'),
    visitDuration: SourcedValue(60, ValueOrigin.estimated, basis: 'défaut de la catégorie jardin'),
    openingHours: OpeningHoursInfo(
      lines: ['8 h – 18 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels de la catégorie jardin',
    ),
  ),
  Place(
    id: 'cyber-parc',
    name: 'Cyber Parc Arsat Moulay Abdeslam',
    category: PlaceCategory.garden,
    location: GeoPoint(31.62690, -7.99820),
    address: 'Avenue Mohammed V',
    cost: SourcedValue(0, ValueOrigin.estimated, basis: 'accès libre supposé, non vérifié'),
    visitDuration: SourcedValue(30, ValueOrigin.estimated, basis: 'défaut de la catégorie parc'),
    openingHours: OpeningHoursInfo(
      lines: ['Tous les jours : 9 h – 19 h'],
      origin: ValueOrigin.assumed,
      basis: _demoHours,
    ),
  ),

  // Souks.
  Place(
    id: 'souk-semmarine',
    name: 'Souk Semmarine',
    category: PlaceCategory.souk,
    location: GeoPoint(31.62830, -7.98790),
    description:
        'Artère principale des souks, au nord de Jemaa el-Fna : textiles, cuir, '
        'lanternes et artisanat sous des treillages de bois.',
    address: 'Souk Semmarine, Médina',
    cost: SourcedValue(0, ValueOrigin.estimated, basis: 'entrée libre, achats non compris'),
    visitDuration: SourcedValue(90, ValueOrigin.estimated, basis: 'défaut de la catégorie souk'),
    openingHours: OpeningHoursInfo(
      lines: ['9 h – 19 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels de la catégorie souk',
    ),
    isPopular: true,
  ),
  Place(
    id: 'souk-teinturiers',
    name: 'Souk des teinturiers',
    category: PlaceCategory.souk,
    location: GeoPoint(31.62990, -7.98950),
    description: 'Ruelles où sèchent les écheveaux de laine teinte aux couleurs vives.',
    cost: SourcedValue(0, ValueOrigin.estimated, basis: 'entrée libre, achats non compris'),
    visitDuration: SourcedValue(30, ValueOrigin.estimated, basis: 'défaut de la catégorie souk'),
  ),
  Place(
    id: 'rahba-kedima',
    name: 'Place Rahba Kedima',
    category: PlaceCategory.souk,
    location: GeoPoint(31.62930, -7.98640),
    description: 'Ancien marché aux épices, entouré d’étals d’herboristes et de vanniers.',
    address: 'Rahba Kedima, Médina',
    cost: SourcedValue(0, ValueOrigin.estimated, basis: 'entrée libre, achats non compris'),
    visitDuration: SourcedValue(30, ValueOrigin.estimated, basis: 'défaut de la catégorie souk'),
    openingHours: OpeningHoursInfo(
      lines: ['9 h – 19 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels de la catégorie souk',
    ),
  ),

  // Restaurants.
  Place(
    id: 'stands-jemaa-el-fna',
    name: 'Stands culinaires de Jemaa el-Fna',
    category: PlaceCategory.restaurant,
    location: GeoPoint(31.62620, -7.98860),
    description:
        'Chaque soir, des stands de grillades, de harira et d’escargots '
        's’installent sur la place.',
    address: 'Place Jemaa el-Fna, Médina',
    cost: SourcedValue(
      80,
      ValueOrigin.estimated,
      basis: 'budget moyen d’un repas, catégorie restaurant',
    ),
    visitDuration: SourcedValue(
      60,
      ValueOrigin.estimated,
      basis: 'défaut de la catégorie restaurant',
    ),
    openingHours: OpeningHoursInfo(
      lines: ['18 h – 23 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels des stands du soir',
    ),
    isPopular: true,
  ),
  Place(
    id: 'terrasses-ferblantiers',
    name: 'Terrasses de la place des Ferblantiers',
    category: PlaceCategory.restaurant,
    location: GeoPoint(31.62050, -7.98480),
    description:
        'Restaurants à terrasse sur une petite place d’artisans du métal, près du palais El Badi.',
    address: 'Place des Ferblantiers, Mellah',
    cost: SourcedValue(
      150,
      ValueOrigin.estimated,
      basis: 'budget moyen d’un repas, catégorie restaurant',
    ),
    visitDuration: SourcedValue(
      75,
      ValueOrigin.estimated,
      basis: 'défaut de la catégorie restaurant',
    ),
  ),

  // Cafés.
  Place(
    id: 'cafes-jemaa-el-fna',
    name: 'Cafés-terrasses de Jemaa el-Fna',
    category: PlaceCategory.cafe,
    location: GeoPoint(31.62560, -7.98960),
    description:
        'Terrasses en étage offrant une vue d’ensemble sur la place, idéales au coucher du soleil.',
    address: 'Place Jemaa el-Fna, Médina',
    cost: SourcedValue(
      30,
      ValueOrigin.estimated,
      basis: 'budget moyen d’une boisson, catégorie café',
    ),
    visitDuration: SourcedValue(45, ValueOrigin.estimated, basis: 'défaut de la catégorie café'),
    openingHours: OpeningHoursInfo(
      lines: ['8 h – 22 h'],
      origin: ValueOrigin.assumed,
      basis: 'horaires habituels de la catégorie café',
    ),
  ),
  Place(
    id: 'cafes-rahba-kedima',
    name: 'Cafés de la Rahba Kedima',
    category: PlaceCategory.cafe,
    location: GeoPoint(31.62950, -7.98610),
    description: 'Cafés à terrasse surplombant l’ancien marché aux épices.',
    cost: SourcedValue(
      30,
      ValueOrigin.estimated,
      basis: 'budget moyen d’une boisson, catégorie café',
    ),
    visitDuration: SourcedValue(40, ValueOrigin.estimated, basis: 'défaut de la catégorie café'),
  ),
];
