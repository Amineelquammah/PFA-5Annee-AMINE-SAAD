# Protocole d'évaluation (figé avant les mesures)

Version évaluée : commit `d8d435b`, 170 lieux, API locale `http://localhost:8001`. Tout est en lecture seule.

## 1. Pertinence des recommandations
- **Jeu d'or** : `jeu_or.json`, 39 recherches (français simple, français précis, cuisine, anglais, arabe, cas difficiles).
- **Règle de pertinence** : un lieu est pertinent si sa catégorie, ou une valeur d'un tag OSM donné, correspond à la règle
  de la recherche (`*` = tag présent). La règle est appliquée par programme aux 170 lieux ; aucun jugement manuel après coup.
- **Recherche sans lieu pertinent** : exclue des moyennes et signalée.
- **Requête** : texte seul, sans budget, temps ni catégorie ; réglages de production ; `limit=100`.
- **Systèmes comparés** (tous existent déjà dans le projet) :
  - `semantique` : `POST /api/v1/recommendations` ;
  - `mots_cles` : repli par mots-clés du moteur (`recommend(..., encoder=None)`), mêmes poids, seule la pertinence change ;
  - `recherche_nom` : `GET /api/v1/pois?q=` avec la phrase entière (recherche dans les noms) ;
  - `notoriete` : `POST /api/v1/recommendations` sans texte.
- **Métriques**, R = nombre de lieux pertinents du catalogue, h = pertinents parmi les 5 premiers :
  - Precision@5 = h / 5 ; Recall@5 = h / R ; Recall@5 maximal possible = min(5, R) / R ;
  - MRR = moyenne de 1 / rang du premier lieu pertinent dans les 100 premiers résultats (0 si aucun).
- **Incertitude** : intervalle à 95 % par bootstrap sur les recherches (10 000 tirages, graine 2026), apparié pour les écarts.
- **Hors sujet** : 5 textes ; on relève la similarité maximale et la présence de la mention « Proche de vos centres d'intérêt ».

## 2. Contraintes de budget et de temps
120 requêtes : budgets 0, 100, 200, 300, 500 MAD × 60, 120, 240, 480 min × 3 rythmes × 2 recherches.
Totaux recalculés à partir de `GET /pois`. Dépassement = coût connu > budget, ou visites > part de temps du rythme.
Puis 12 programmes (300 MAD ; 120, 240, 480 min ; rythme équilibré ; 4 recherches) sont passés à `POST /itineraries` :
la durée totale, marche comprise, dépasse-t-elle le temps disponible ?

## 3. Itinéraires
20 tirages de 4 à 8 lieux (graine 2026), matrice OSRM à pied. Temps de marche de l'ordre tiré, du plus proche voisin,
de NN + 2-opt (code de production) et de l'optimum (toutes les permutations). Départ fixe, sans retour.

## 4. Temps de réponse
Mesurés seuls, après un appel de chauffe : 40 listes, 39 recommandations, 10 itinéraires de 5 lieux. Médiane, p95 et maximum.

## Limite de temps
120 s par étape (`timeout`). Chaque mesure est écrite dès qu'elle est obtenue ; un arrêt conserve les résultats partiels.
