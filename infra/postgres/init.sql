-- Exécuté une seule fois, à la création du volume PostgreSQL.
-- L'image postgis active déjà PostGIS dans la base principale (script 10_postgis.sh).
-- Les migrations Alembic recréent aussi les extensions (IF NOT EXISTS) : elles ne dépendent pas de ce fichier.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Base dédiée aux tests automatisés (isolée des données de développement).
CREATE DATABASE tourisme_test;
\connect tourisme_test
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
