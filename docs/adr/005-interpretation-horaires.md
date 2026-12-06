# ADR 005 : interprétation des horaires d'ouverture OSM

**Statut :** accepté (semaine 2, étape E4)

## Contexte
149 des 823 lieux nettoyés ont un tag `opening_hours` (107 valeurs distinctes). La syntaxe OSM est
riche : saisons, passage de minuit, heures étendues, fins ouvertes, lever et coucher du soleil,
commentaires. L'optimiseur et l'API doivent savoir si un lieu est ouvert à un instant donné, sans
jamais prendre un horaire inconnu pour une fermeture.

## Décisions
1. **Bibliothèque `opening-hours-py` 2.1.6** (liaison Python de `opening-hours-rs`, MIT/Apache-2.0,
   sans dépendance Python, roue binaire pour Linux).
2. **Logique métier dans `app/domain/opening_hours/`**, partagée par le pipeline
   (`etl/hours/`) et la future API. Elle ne dépend ni de la base ni de l'ETL.
3. **Quatre corrections tolérantes, nommées et tracées**, appliquées seulement quand l'intention
   est claire (voir `docs/opening-hours.md`). La valeur brute est toujours conservée.
4. **Couche d'évaluation prudente** au-dessus de la bibliothèque. Une fermeture inconnue n'est
   jamais `CLOSED` : l'incertitude d'une fin ouverte se propage au-delà de minuit, et la suite
   après minuit d'une séance coupée par une autre règle devient `UNKNOWN`.
5. **Statuts** : `osm_parsed` signifie « interprété » ; `verified` reste réservé à une vérification
   manuelle ; aucun horaire de repli n'est appliqué en E4.

## Alternatives écartées
- `pyopening-hours` 0.3.0 : abandonné depuis 2015, sous licence GPLv3, dépend d'un moteur
  JavaScript.
- `osm-opening-hours` 0.1.1 et `opening-hours` 0.1.1 : abandonnés depuis 2016, couverture partielle.
- **Analyseur maison** : possible pour les formats observés, mais long à rendre correct (passage de
  minuit, saisons, soleil, fuseau). Il aurait été moins fiable qu'une implémentation qui suit la
  spécification.

## Justification
Un test préalable a montré que la bibliothèque accepte les 107 valeurs réelles. Les écarts trouvés
viennent de syntaxes non standard dans les données, traitées par les corrections, et de deux
comportements jugés trop affirmatifs (fermeture devinée à minuit, suite de la veille supprimée),
traités par la couche d'évaluation. Tous sont couverts par des tests de non-régression sur les
valeurs réelles (`tests/fixtures/hours/real_values.yaml`).

## Conséquences
- Nouvelle dépendance figée dans `requirements.txt` ; l'image Docker doit être reconstruite
  (`docker compose build api`).
- Une mise à jour de la bibliothèque doit repasser les tests des valeurs réelles, qui détectent tout
  changement de sens.
- Les expressions évaluées sont conservées (`evaluated`) : l'API pourra les réévaluer à n'importe
  quelle date.
