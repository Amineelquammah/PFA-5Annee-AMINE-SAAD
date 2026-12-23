/// Libellés français des cuisines OSM (tag `cuisine`) présentes dans le catalogue.
abstract final class CuisineLabels {
  static const _labels = {
    'african': 'africaine',
    'american': 'américaine',
    'arab': 'arabe',
    'asian': 'asiatique',
    'barbecue': 'barbecue',
    'berber': 'berbère',
    'breakfast': 'petit-déjeuner',
    'burger': 'burgers',
    'cafe': 'café',
    'cake': 'gâteaux',
    'chicken': 'poulet',
    'coffee_shop': 'café',
    'crepe': 'crêpes',
    'curry': 'curry',
    'deli': 'épicerie fine',
    'fish': 'poisson',
    'french': 'française',
    'friture': 'friture',
    'grill': 'grillades',
    'ice_cream': 'glaces',
    'indian': 'indienne',
    'international': 'internationale',
    'italian': 'italienne',
    'italian_pizza': 'pizza italienne',
    'japanese': 'japonaise',
    'local': 'locale',
    'maroccan': 'marocaine', // Faute de saisie présente dans OSM.
    'mediterranean': 'méditerranéenne',
    'mexican': 'mexicaine',
    'moroccan': 'marocaine',
    'oriental': 'orientale',
    'pasta': 'pâtes',
    'pizza': 'pizza',
    'regional': 'régionale',
    'salad': 'salades',
    'sandwich': 'sandwichs',
    'seafood': 'fruits de mer',
    'steak_house': 'viandes grillées',
    'sushi': 'sushis',
    'tajine': 'tajines',
    'tapas': 'tapas',
    'tea': 'thé',
    'thai': 'thaïlandaise',
    'western': 'occidentale',
  };

  /// « moroccan;ice_cream » → « Marocaine, glaces ». Une valeur sans libellé est
  /// affichée telle qu'elle est saisie dans OSM, sans tiret bas.
  static String format(String cuisine) {
    final labels = {
      for (final value in cuisine.split(';').map((v) => v.trim()).where((v) => v.isNotEmpty))
        _labels[value.toLowerCase()] ?? value.replaceAll('_', ' '),
    };
    final text = labels.join(', ');
    return text.isEmpty ? text : text[0].toUpperCase() + text.substring(1);
  }
}
