# ADR 004 : environnement Docker dès la semaine 1 et SQLAlchemy synchrone

**Statut :** accepté (semaine 1)

## Décisions
1. **Docker Compose dès le départ** avec `db` (PostGIS) et `api` (FastAPI, code monté et
   rechargement à chaud). Les tests tournent dans le conteneur, sur une base dédiée `tourisme_test`.
2. **SQLAlchemy en mode synchrone** : FastAPI exécute les endpoints synchrones dans un pool de threads.
3. **Énumérations en VARCHAR + CHECK** plutôt qu'en types ENUM PostgreSQL natifs.

## Justification
1. Le même environnement chez le développeur, pour le jury et pour la démonstration ; pas de
   « ça marche sur ma machine ».
2. Au volume visé, l'asynchrone n'apporte pas de gain mesurable, mais ajoute de la complexité
   (pilotes, sessions, tests).
3. Ajouter une valeur ne demande qu'une migration triviale.

## Conséquences
- Ports publiés côté hôte : 5433 (PostgreSQL) et 8001 (API), pour éviter les conflits avec
  d'autres services locaux. Les deux sont configurables dans `.env`.
