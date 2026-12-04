# ADR 002 : authentification différée (phase 2)

**Statut :** accepté (semaine 1)

## Décision
Le MVP fonctionne sans compte utilisateur. Les préférences (catégories, budget, temps) sont
stockées sur le téléphone et envoyées avec chaque requête de recommandation.

## Justification
- L'authentification n'apporte rien aux fonctionnalités évaluées : recommandation et optimisation.
- Une API sans état est plus simple à tester et à faire évoluer.

## Conséquences
- `itineraries` ne contient pas encore de `user_id`. La colonne sera ajoutée par une migration
  avec la table `users`, si le planning le permet (semaine 9, en bonus).
