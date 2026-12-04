# Marrakech Tourisme : recommandation et optimisation d'itinéraires

Projet de fin d'études : application mobile qui recommande des lieux touristiques à Marrakech
selon les centres d'intérêt, le budget et le temps disponible, puis optimise l'ordre des visites.

| Couche | Technologies |
|---|---|
| Mobile | Flutter, flutter_map (OpenStreetMap) |
| API | Python 3.11.9, FastAPI, SQLAlchemy 2, Alembic |
| Données | PostgreSQL 16 + PostGIS 3.4 |
| Recommandation | Sentence Transformers (contenu) + préférences + popularité |
| Itinéraires | OSRM, Nearest Neighbor + 2-opt |

## Prérequis

- Docker Desktop (WSL2)
- Git
- Flutter (à partir de la semaine 3)

> Garder le projet **hors de OneDrive**, dans un chemin sans espaces ni accents (ex. `C:\Dev\PFA_Tourisme`).

## Démarrage

```powershell
Copy-Item .env.example .env
docker compose up -d --build --wait
docker compose exec api alembic upgrade head
```

- API : http://localhost:8001/health
- Documentation interactive : http://localhost:8001/docs

## Commandes utiles

| Action | Commande |
|---|---|
| Lancer les tests | `docker compose run --rm api pytest` |
| Tests + couverture | `docker compose run --rm api pytest --cov=app --cov-report=term-missing` |
| Lint / format | `docker compose run --rm api sh -c "ruff check . && ruff format --check ."` |
| Nouvelle migration | `docker compose run --rm api alembic revision --autogenerate -m "description"` |
| Logs de l'API | `docker compose logs -f api` |
| Console SQL | `docker compose exec db psql -U tourisme -d tourisme` |
| Tout réinitialiser | `docker compose down -v` |

## Organisation

```
backend/
  app/
    api/           routes HTTP (minces : validation + délégation)
    core/          configuration, base de données, logs
    models/        modèles SQLAlchemy / PostGIS
    schemas/       contrats d'API (Pydantic)
    services/      logique métier
  alembic/         migrations versionnées du schéma
  tests/           tests (base PostgreSQL dédiée, transaction annulée par test)
infra/postgres/    initialisation de PostgreSQL (extensions, base de test)
docs/adr/          décisions d'architecture argumentées
```

## Méthode de travail

- `main` ne contient que des versions validées, taguées `v0.x`.
- Une branche `feature/<sujet>` par lot de travail, messages au format *Conventional Commits*.
- Chaque version est validée par une liste de critères vérifiables avant la fusion.
