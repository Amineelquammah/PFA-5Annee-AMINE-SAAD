"""E6.3 : chargement transactionnel du catalogue E5.7 dans PostgreSQL/PostGIS (ADR 007, D4).

Lecture et conversion (E6.2) ont lieu avant toute connexion. Le chargement tient ensuite dans une
seule transaction, en READ COMMITTED, ouverte par le verrou consultatif du chargeur :

1. verrou `LOAD_LOCK_KEY` ;
2. contrôle d'idempotence : catalogue déjà chargé -> fin sans écriture ;
   - immédiatement après, refus d'un lieu `manual` portant un `place_id` du catalogue (G),
     avant toute écriture (catégories, `catalogue_loads`, lieux) ;
3. UPSERT des catégories ;
4. ligne `catalogue_loads` ;
5. classement des lieux, puis UPSERT par `place_id` (identifiants SQL conservés) ;
6. désactivation des lieux `osm` actifs absents du catalogue ;
7. compteurs, puis contrôle de l'invariant ;
8. COMMIT (unicité différée de `rank` vérifiée à ce moment).

Toute erreur annule la transaction entière : la base reste dans l'état du chargement précédent.
Les itinéraires ne sont jamais lus ni écrits.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from geoalchemy2 import Geography
from sqlalchemy import String, all_, any_, bindparam, cast, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.elements import BindParameter

from app.core.config import get_settings
from app.core.database import build_engine
from app.models.catalogue_load import CatalogueLoad
from app.models.category import Category
from app.models.enums import PoiSource
from app.models.poi import Poi
from etl.load.mapping import LoadPlan, build_load_plan
from etl.load.reader import read_publication
from etl.settings import EtlConfig

# Clé du verrou consultatif transactionnel (ADR 007, A) : constante littérale 64 bits, réservée au
# chargeur du catalogue ; la réinitialisation manuelle (F) prend la même. Jamais calculée à
# l'exécution (pas de hashtext()).
LOAD_LOCK_KEY = 0x5046_4145_3600_0007

# Isolation imposée explicitement (ADR 007, B) : chaque instruction prend un nouvel instantané,
# donc un chargement qui obtient le verrou après un autre voit ce que celui-ci a validé.
ISOLATION_LEVEL = "READ COMMITTED"

LOADED = "loaded"
ALREADY_LOADED = "already_loaded"

POIS = Poi.__table__
CATEGORIES = Category.__table__
LOADS = CatalogueLoad.__table__

# Colonnes jamais écrites par le chargeur (ADR 007, D) : conservées sur une ligne existante.
PROTECTED_POI_COLUMNS = frozenset(
    {"id", "created_at", "popularity_score", "embedding", "curation_status"}
)
# Clés de la conversion (E6.2) qui ne sont pas des colonnes : résolues ici (D-D, category_id).
PLAN_ONLY_KEYS = frozenset({"category_code", "lon", "lat"})
POINT = Geography(geometry_type="POINT", srid=4326)
MAX_LISTED = 10


class LoadError(Exception):
    """Échec d'une étape du chargement ; l'erreur d'origine est conservée dans __cause__.

    Les erreurs de lecture (LoadInputError) et de conversion (LoadMappingError) ne sont pas
    enveloppées : elles portent déjà la liste de leurs problèmes et surviennent avant toute
    connexion."""

    def __init__(self, step: str, message: str) -> None:
        super().__init__(f"{step} : {message}")
        self.step = step


@dataclass(frozen=True)
class LoadResult:
    """Résumé d'un chargement. Catalogue déjà chargé : compteurs à 0 et `catalogue_load_id` du
    dernier chargement réussi."""

    run_id: str
    status: str  # LOADED ou ALREADY_LOADED
    catalogue_load_id: int
    inserted: int
    updated: int
    reactivated: int
    deactivated: int


@dataclass(frozen=True)
class Classification:
    """Classement des lieux du catalogue d'après l'état de pois lu sous le verrou (D4)."""

    inserted: int
    updated: int
    reactivated: int


def run_load(
    config: EtlConfig,
    *,
    run: str = "latest",
    processed_dir: Path | None = None,
    database_url: str | None = None,
) -> LoadResult:
    """E6.3 : charge la publication E5.7 de la collecte `run` dans la base.

    Lève LoadInputError ou LoadMappingError (publication refusée, aucune connexion ouverte) ou
    LoadError (étape nommée, transaction annulée).
    """
    publication = read_publication(
        processed_dir or config.processed_dir, run, config.config_dir, config.categories
    )
    plan = build_load_plan(publication)

    engine = build_engine(database_url or get_settings().database_url)
    try:
        return _load(engine, plan)
    finally:
        engine.dispose()


@contextlib.contextmanager
def _step(name: str) -> Iterator[None]:
    """Enveloppe les erreurs de base de données dans LoadError, avec le nom de l'étape."""
    try:
        yield
    except SQLAlchemyError as exc:
        raise LoadError(name, _describe(exc)) from exc


def _describe(exc: SQLAlchemyError) -> str:
    origin = getattr(exc, "orig", None) or exc
    lines = str(origin).strip().splitlines()
    return lines[0] if lines else type(origin).__name__


def _load(engine: Engine, plan: LoadPlan) -> LoadResult:
    with _step("connexion"):
        connection = engine.connect().execution_options(isolation_level=ISOLATION_LEVEL)
    with connection:
        with _step("connexion"):
            transaction = connection.begin()
        try:
            result = _apply(connection, plan)
            if result.status == ALREADY_LOADED:
                transaction.rollback()  # aucune écriture : le verrou est simplement libéré
            else:
                with _step("validation"):  # COMMIT : uq_pois_rank (différée) vérifiée ici
                    transaction.commit()
            return result
        except BaseException:
            # L'erreur d'origine est relancée ; si le rollback échoue lui-même (connexion
            # perdue), la fermeture de la connexion abandonne la transaction côté serveur.
            if transaction.is_active:
                with contextlib.suppress(SQLAlchemyError):
                    transaction.rollback()
            raise


def _apply(connection: Connection, plan: LoadPlan) -> LoadResult:
    with _step("verrou"):
        acquire_lock(connection)

    with _step("idempotence"):
        last = last_catalogue_load(connection)
    if last is not None and last[1] == plan.catalogue_sha256:
        return LoadResult(plan.run_id, ALREADY_LOADED, last[0], 0, 0, 0, 0)

    place_ids = [poi["place_id"] for poi in plan.pois]
    with _step("lieux manuels"):
        collisions = manual_collisions(connection, place_ids)
    if collisions:
        raise LoadError(
            "lieux manuels",
            f"{len(collisions)} lieu(x) de source manual portent un place_id du catalogue "
            f"({_listed(collisions)}) ; chargement refusé (ADR 007, G)",
        )

    with _step("catégories"):
        category_ids = upsert_categories(connection, plan.categories)
    with _step("catalogue_loads"):
        load_id = insert_catalogue_load(connection, plan)
    with _step("classement"):
        counts = classify(connection, place_ids)
    with _step("lieux"):
        upsert_pois(connection, plan.pois, category_ids, load_id)
    with _step("désactivation"):
        deactivated = deactivate_missing(connection, place_ids)
    with _step("compteurs"):
        finish_catalogue_load(connection, load_id, counts, deactivated)
    check_invariant(counts, plan.places_count)

    return LoadResult(
        run_id=plan.run_id,
        status=LOADED,
        catalogue_load_id=load_id,
        inserted=counts.inserted,
        updated=counts.updated,
        reactivated=counts.reactivated,
        deactivated=deactivated,
    )


def _listed(values: Sequence[str]) -> str:
    shown = ", ".join(values[:MAX_LISTED])
    return shown if len(values) <= MAX_LISTED else f"{shown}, …"


def _place_ids(values: Sequence[str]) -> BindParameter[list[str]]:
    """Liste de place_id passée comme un seul tableau (ANY / ALL)."""
    return bindparam("place_ids", list(values), type_=ARRAY(String))


# ---------------------------------------------------------------------------
# Étapes de D4
# ---------------------------------------------------------------------------


def acquire_lock(connection: Connection) -> None:
    """Étape 1 : verrou consultatif transactionnel, libéré au COMMIT ou au ROLLBACK."""
    connection.execute(
        text("SELECT pg_advisory_xact_lock(CAST(:key AS bigint))"), {"key": LOAD_LOCK_KEY}
    )


def last_catalogue_load(connection: Connection) -> tuple[int, str] | None:
    """Étape 2 : dernier chargement réussi, celui d'id le plus grand (ADR 007, C)."""
    row = connection.execute(
        select(LOADS.c.id, LOADS.c.catalogue_sha256).order_by(LOADS.c.id.desc()).limit(1)
    ).first()
    return None if row is None else (row.id, row.catalogue_sha256)


def manual_collisions(connection: Connection, place_ids: Sequence[str]) -> list[str]:
    """Lieux de source manual dont le place_id figure dans le catalogue (ADR 007, G)."""
    rows = connection.execute(
        select(POIS.c.place_id)
        .where(POIS.c.source == PoiSource.MANUAL, POIS.c.place_id == any_(_place_ids(place_ids)))
        .order_by(POIS.c.place_id)
    )
    return list(rows.scalars())


def upsert_categories(
    connection: Connection, categories: Sequence[Mapping[str, Any]]
) -> dict[str, int]:
    """Étape 3 : UPSERT par code, sans suppression ; renvoie code -> id."""
    statement = insert(CATEGORIES).values([dict(category) for category in categories])
    columns = {key for category in categories for key in category} - {"code"}
    statement = statement.on_conflict_do_update(
        index_elements=[CATEGORIES.c.code],
        set_={column: statement.excluded[column] for column in sorted(columns)}
        | {"updated_at": func.now()},
    ).returning(CATEGORIES.c.code, CATEGORIES.c.id)
    return {row.code: row.id for row in connection.execute(statement)}


def insert_catalogue_load(connection: Connection, plan: LoadPlan) -> int:
    """Étape 4 : ligne catalogue_loads, compteurs à 0 (mis à jour à l'étape 7)."""
    return connection.execute(
        insert(LOADS)
        .values(
            run_id=plan.run_id,
            catalogue_sha256=plan.catalogue_sha256,
            enriched_sha256=plan.enriched_sha256,
            curation_sha256=plan.curation_sha256,
            categories_sha256=plan.categories_sha256,
            decisions_sha256=plan.decisions_sha256,
            places_count=plan.places_count,
        )
        .returning(LOADS.c.id)
    ).scalar_one()


def classify(connection: Connection, place_ids: Sequence[str]) -> Classification:
    """Avant l'UPSERT : absent -> inserted, actif -> updated, inactif -> reactivated (D4)."""
    rows = connection.execute(
        select(POIS.c.place_id, POIS.c.is_active).where(
            POIS.c.place_id == any_(_place_ids(place_ids))
        )
    )
    existing = {row.place_id: row.is_active for row in rows}
    active = sum(1 for is_active in existing.values() if is_active)
    return Classification(
        inserted=len(place_ids) - len(existing),
        updated=active,
        reactivated=len(existing) - active,
    )


def _poi_row(poi: Mapping[str, Any], category_ids: Mapping[str, int], load_id: int) -> dict:
    row = {key: value for key, value in poi.items() if key not in PLAN_ONLY_KEYS}
    row["category_id"] = category_ids[poi["category_code"]]
    # D-D : géométrie construite par PostGIS à partir des nombres du catalogue, EPSG:4326.
    row["geom"] = cast(func.ST_SetSRID(func.ST_MakePoint(poi["lon"], poi["lat"]), 4326), POINT)
    row["catalogue_load_id"] = load_id
    row["is_active"] = True
    return row


def upsert_pois(
    connection: Connection,
    pois: Sequence[Mapping[str, Any]],
    category_ids: Mapping[str, int],
    load_id: int,
) -> None:
    """Étape 5 : UPSERT par place_id ; id, created_at et colonnes protégées conservés (D)."""
    if not pois:
        return
    rows = [_poi_row(poi, category_ids, load_id) for poi in pois]
    columns = {key for row in rows for key in row}
    if protected := sorted(columns & PROTECTED_POI_COLUMNS):
        raise LoadError("lieux", f"colonnes protégées dans la conversion : {protected}")
    statement = insert(POIS).values(rows)
    statement = statement.on_conflict_do_update(
        index_elements=[POIS.c.place_id],
        set_={column: statement.excluded[column] for column in sorted(columns - {"place_id"})}
        | {"updated_at": func.now()},
    )
    connection.execute(statement)


def deactivate_missing(connection: Connection, place_ids: Sequence[str]) -> int:
    """Étape 6 : lieux osm actifs absents du catalogue (E) ; renvoie leur nombre.

    catalogue_load_id, enriched et les autres colonnes sont conservés ; jamais de suppression.
    """
    result = connection.execute(
        update(POIS)
        .where(
            POIS.c.source == PoiSource.OSM,
            POIS.c.is_active.is_(True),
            POIS.c.place_id != all_(_place_ids(place_ids)),
        )
        .values(
            is_active=False,
            rank=None,
            rank_in_category=None,
            phase=None,
            updated_at=func.now(),
        )
        .returning(POIS.c.id)
    )
    return len(result.all())


def finish_catalogue_load(
    connection: Connection, load_id: int, counts: Classification, deactivated: int
) -> None:
    """Étape 7 : compteurs de la ligne catalogue_loads."""
    connection.execute(
        update(LOADS)
        .where(LOADS.c.id == load_id)
        .values(
            inserted=counts.inserted,
            updated=counts.updated,
            reactivated=counts.reactivated,
            deactivated=deactivated,
        )
    )


def check_invariant(counts: Classification, places_count: int) -> None:
    """inserted + updated + reactivated = places_count, sinon annulation (D4)."""
    total = counts.inserted + counts.updated + counts.reactivated
    if total != places_count:
        raise LoadError(
            "invariant",
            f"inserted ({counts.inserted}) + updated ({counts.updated}) + reactivated "
            f"({counts.reactivated}) = {total}, attendu {places_count} (places_count)",
        )
