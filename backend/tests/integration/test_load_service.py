"""E6.3 : service transactionnel de chargement (ADR 007, D4, amendement E6.3 A à G).

Tests sur tourisme_test uniquement, avec de vrais COMMIT (fixture committed_engine, qui vide les
tables après chaque test). Le service reçoit toujours `database_url=test_db_url` : sa valeur par
défaut désigne la base tourisme. Les publications E5.7 sont générées dans tmp_path
(tests.unit.load_helpers) ; backend/data n'est jamais lu.

Seules des étapes internes du service sont remplacées (panne simulée, classement faussé, moteur
interdit) ; verrou, isolation, contraintes, COMMIT et ROLLBACK sont ceux de PostgreSQL/PostGIS.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url

from etl.load import service
from etl.load.mapping import LoadMappingError, LoadPlan, build_load_plan
from etl.load.reader import LoadInputError, read_publication
from etl.load.service import (
    ALREADY_LOADED,
    LOAD_LOCK_KEY,
    LOADED,
    Classification,
    LoadError,
    LoadResult,
    acquire_lock,
    run_load,
)
from etl.settings import EtlConfig
from tests.unit.load_helpers import RUN_ID, copy_config, place_record, write_publication

RUN_A = RUN_ID
RUN_B = "20261207T090000Z"
RUN_C = "20261208T090000Z"
WAIT_TIMEOUT = 20  # secondes : un blocage fait échouer le test au lieu de le figer

PROTECTED = ("id", "created_at", "popularity_score", "embedding", "curation_status")
SNAPSHOT_TABLES = {
    "categories": "id",
    "catalogue_loads": "id",
    "pois": "id",
    "itineraries": "id",
    "itinerary_stops": "itinerary_id, position",
}


# ---------------------------------------------------------------------------
# Catalogues de test
# ---------------------------------------------------------------------------


def place(osm_id: int, rank: int, category: str = "monument") -> dict[str, Any]:
    return place_record(osm_id, category=category, rank=rank, rank_in_category=rank)


def catalogue_a() -> list[dict[str, Any]]:
    """osm:node/1 (rang 1), osm:node/2 (musée, rang 2), osm:node/3 (rang 3)."""
    return [place(1, 1), place(2, 2, "museum"), place(3, 3)]


def catalogue_b() -> list[dict[str, Any]]:
    """Depuis A : rangs de node/1 et node/2 échangés, node/3 retiré, node/4 ajouté."""
    return [place(1, 2), place(2, 1, "museum"), place(4, 3)]


def catalogue_c() -> list[dict[str, Any]]:
    """Quatre lieux, rangs 1 à 4."""
    return [place(1, 1), place(2, 2, "museum"), place(3, 3), place(4, 4)]


@dataclass
class Loader:
    config: EtlConfig
    processed: Path
    url: str

    def publish(self, places: list[dict[str, Any]], run_id: str) -> None:
        write_publication(self.processed, self.config, places, run_id=run_id)

    def load(self, run_id: str, url: str | None = None) -> LoadResult:
        return run_load(
            self.config, run=run_id, processed_dir=self.processed, database_url=url or self.url
        )

    def publish_and_load(self, places: list[dict[str, Any]], run_id: str) -> LoadResult:
        self.publish(places, run_id)
        return self.load(run_id)

    def plan(self, run_id: str) -> LoadPlan:
        publication = read_publication(
            self.processed, run_id, self.config.config_dir, self.config.categories
        )
        return build_load_plan(publication)


@pytest.fixture
def loader(committed_engine: Engine, test_db_url: str, tmp_path: Path) -> Loader:
    return Loader(copy_config(tmp_path), tmp_path / "processed", test_db_url)


# ---------------------------------------------------------------------------
# Lecture de la base (toujours sur une nouvelle connexion, après COMMIT)
# ---------------------------------------------------------------------------


def query(engine: Engine, sql: str, **params: Any) -> list[dict[str, Any]]:
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(sql), params).mappings()]


def scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(sql), params).scalar_one()


def execute(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params)


def snapshot(engine: Engine) -> dict[str, list[dict[str, Any]]]:
    """Contenu complet des tables touchées ou protégées par le chargeur."""
    return {
        table: query(engine, f"SELECT * FROM {table} ORDER BY {order}")
        for table, order in SNAPSHOT_TABLES.items()
    }


def pois_by_place(engine: Engine) -> dict[str, dict[str, Any]]:
    rows = query(
        engine,
        "SELECT p.*, c.code AS category_code, ST_X(p.geom::geometry) AS lon, "
        "ST_Y(p.geom::geometry) AS lat, ST_SRID(p.geom::geometry) AS srid "
        "FROM pois p JOIN categories c ON c.id = p.category_id",
    )
    return {row["place_id"]: row for row in rows}


def loads(engine: Engine) -> list[dict[str, Any]]:
    return query(engine, "SELECT * FROM catalogue_loads ORDER BY id")


def insert_manual(engine: Engine, place_id: str, rank: int) -> int:
    """Lieu de source manual actif (une catégorie doit déjà exister)."""
    return execute(
        engine,
        "INSERT INTO pois (place_id, source, name, category_id, geom, coord_precision, enriched, "
        "rank, rank_in_category, phase) "
        "SELECT :place_id, 'manual', 'Riad saisi à la main', id, "
        "ST_GeogFromText('SRID=4326;POINT(-7.99 31.63)'), 'exact', '{}'::jsonb, :rank, 1, 'fill' "
        "FROM categories WHERE code = 'monument' RETURNING id",
        place_id=place_id,
        rank=rank,
    ).scalar_one()


def insert_itinerary(engine: Engine, poi_id: int) -> None:
    with engine.begin() as connection:
        itinerary_id = connection.execute(
            text(
                "INSERT INTO itineraries (start_geom, start_time, time_budget_min, budget_mad, "
                "routing_provider, total_distance_m, total_travel_s, total_visit_min, "
                "total_cost_mad) VALUES (ST_GeogFromText('SRID=4326;POINT(-7.9939 31.6237)'), "
                "'2026-12-20T09:00:00+00', 240, 300, 'haversine', 480, 400, 45, 0) RETURNING id"
            )
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO itinerary_stops (itinerary_id, position, poi_id, arrival_time, "
                "departure_time, leg_distance_m, leg_duration_s, hours_status) VALUES "
                "(:itinerary_id, 0, :poi_id, '2026-12-20T09:07:00+00', "
                "'2026-12-20T09:52:00+00', 480, 400, 'unknown')"
            ),
            {"itinerary_id": itinerary_id, "poi_id": poi_id},
        )


def protected_values(engine: Engine, place_ids: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    rows = query(
        engine,
        f"SELECT place_id, {', '.join(PROTECTED)} FROM pois WHERE place_id = ANY(:ids)",
        ids=list(place_ids),
    )
    return {row.pop("place_id"): row for row in rows}


# ---------------------------------------------------------------------------
# Concurrence : verrou tenu par le test, chargements dans des threads
# ---------------------------------------------------------------------------


class Worker(threading.Thread):
    """Exécute `target` dans un thread ; outcome() relance son exception éventuelle."""

    def __init__(self, target: Callable[[], Any]) -> None:
        super().__init__(daemon=True)
        self.target = target
        self.result: Any = None
        self.error: BaseException | None = None

    def run(self) -> None:
        try:
            self.result = self.target()
        except BaseException as exc:  # relancée dans le thread du test par outcome()
            self.error = exc

    def outcome(self) -> Any:
        self.join(WAIT_TIMEOUT)
        assert not self.is_alive(), "thread toujours bloqué après le délai"
        if self.error is not None:
            raise self.error
        return self.result


def lock_waiters(engine: Engine) -> int:
    """Demandes du verrou LOAD_LOCK_KEY en attente (clé 64 bits : classid, objid, objsubid 1)."""
    return scalar(
        engine,
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted "
        "AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) "
        "AND classid = :classid AND objid = :objid AND objsubid = 1",
        classid=LOAD_LOCK_KEY >> 32,
        objid=LOAD_LOCK_KEY & 0xFFFF_FFFF,
    )


def wait_for_waiters(engine: Engine, expected: int) -> None:
    deadline = time.monotonic() + WAIT_TIMEOUT
    while lock_waiters(engine) < expected:
        if time.monotonic() > deadline:
            pytest.fail(f"{expected} attente(s) du verrou attendue(s), non observée(s)")
        time.sleep(0.05)


@contextlib.contextmanager
def held_lock(engine: Engine) -> Iterator[Connection]:
    """Tient le verrou du chargeur dans une transaction du test ; libéré à la sortie."""
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            acquire_lock(connection)
            yield connection
        finally:
            if transaction.is_active:
                transaction.rollback()


def repeatable_read_url(url: str) -> str:
    """URL dont les connexions ouvrent par défaut leurs transactions en REPEATABLE READ."""
    options = {"options": "-c default_transaction_isolation=repeatable\\ read"}
    return make_url(url).update_query_dict(options).render_as_string(hide_password=False)


# ---------------------------------------------------------------------------
# Premier chargement
# ---------------------------------------------------------------------------


def test_first_load_writes_categories_load_row_and_places(
    loader: Loader, committed_engine: Engine
) -> None:
    places = catalogue_a()
    result = loader.publish_and_load(places, RUN_A)
    plan = loader.plan(RUN_A)

    assert result == LoadResult(RUN_A, LOADED, result.catalogue_load_id, 3, 0, 0, 0)

    [load] = loads(committed_engine)
    assert load["id"] == result.catalogue_load_id
    for field in (
        "run_id",
        "catalogue_sha256",
        "enriched_sha256",
        "curation_sha256",
        "categories_sha256",
        "decisions_sha256",
        "places_count",
    ):
        assert load[field] == getattr(plan, field), field
    assert (load["inserted"], load["updated"], load["reactivated"], load["deactivated"]) == (
        3, 0, 0, 0,
    )  # fmt: skip

    categories = {row["code"]: row for row in query(committed_engine, "SELECT * FROM categories")}
    assert len(categories) == 9
    for expected in plan.categories:
        row = categories[expected["code"]]
        assert {key: row[key] for key in expected} == expected

    rows = pois_by_place(committed_engine)
    assert set(rows) == {poi["place_id"] for poi in plan.pois}
    for poi, source in zip(plan.pois, places, strict=True):
        row = rows[poi["place_id"]]
        for key, value in poi.items():
            assert row[key] == value, (poi["place_id"], key)
        assert row["enriched"] == source  # enregistrement complet, selection comprise
        assert row["catalogue_load_id"] == result.catalogue_load_id
        assert row["is_active"] is True
        assert row["created_at"] == row["updated_at"]

    by_category = query(
        committed_engine,
        "SELECT c.code, count(*) AS n FROM pois p JOIN categories c ON c.id = p.category_id "
        "WHERE p.is_active GROUP BY c.code",
    )
    assert {row["code"]: row["n"] for row in by_category} == {"monument": 2, "museum": 1}


def test_geometry_is_built_by_postgis_from_catalogue_coordinates(
    loader: Loader, committed_engine: Engine
) -> None:
    places = catalogue_a()
    places[1]["coordinates"].update(lat=31.6237005, lon=-7.9939441)
    loader.publish_and_load(places, RUN_A)

    rows = pois_by_place(committed_engine)
    for source in places:
        row = rows[source["place_id"]]
        assert (row["lon"], row["lat"]) == (
            source["coordinates"]["lon"],
            source["coordinates"]["lat"],
        )
        assert row["srid"] == 4326


# ---------------------------------------------------------------------------
# Idempotence et rechargements
# ---------------------------------------------------------------------------


def test_same_catalogue_is_not_reloaded(loader: Loader, committed_engine: Engine) -> None:
    first = loader.publish_and_load(catalogue_a(), RUN_A)
    before = snapshot(committed_engine)

    second = loader.load(RUN_A)

    assert second == LoadResult(RUN_A, ALREADY_LOADED, first.catalogue_load_id, 0, 0, 0, 0)
    assert snapshot(committed_engine) == before  # aucune écriture, updated_at compris
    assert len(loads(committed_engine)) == 1


def test_new_catalogue_updates_inserts_deactivates_and_swaps_ranks(
    loader: Loader, committed_engine: Engine
) -> None:
    first = loader.publish_and_load(catalogue_a(), RUN_A)
    before = pois_by_place(committed_engine)

    result = loader.publish_and_load(catalogue_b(), RUN_B)

    assert (result.inserted, result.updated, result.reactivated, result.deactivated) == (1, 2, 0, 1)
    assert result.inserted + result.updated + result.reactivated == len(catalogue_b())
    load = loads(committed_engine)[-1]
    assert load["id"] == result.catalogue_load_id
    assert (load["inserted"], load["updated"], load["reactivated"], load["deactivated"]) == (
        1, 2, 0, 1,
    )  # fmt: skip
    assert load["inserted"] + load["updated"] + load["reactivated"] == load["places_count"]

    after = pois_by_place(committed_engine)
    # Identifiants SQL conservés ; rangs échangés acceptés au COMMIT (uq_pois_rank différée).
    for place_id in ("osm:node/1", "osm:node/2"):
        assert after[place_id]["id"] == before[place_id]["id"]
        assert after[place_id]["catalogue_load_id"] == result.catalogue_load_id
    assert after["osm:node/1"]["rank"] == 2
    assert after["osm:node/2"]["rank"] == 1
    assert after["osm:node/4"]["rank"] == 3

    removed = after["osm:node/3"]
    assert removed["id"] == before["osm:node/3"]["id"]
    assert removed["is_active"] is False
    assert (removed["rank"], removed["rank_in_category"], removed["phase"]) == (None, None, None)
    assert removed["catalogue_load_id"] == first.catalogue_load_id  # dernier chargement connu
    assert removed["enriched"] == before["osm:node/3"]["enriched"]
    assert removed["enriched"]["selection"]["rank"] == 3
    assert removed["updated_at"] > before["osm:node/3"]["updated_at"]


def test_previous_catalogue_is_reloaded_and_reactivates_places(
    loader: Loader, committed_engine: Engine
) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    original = pois_by_place(committed_engine)
    loader.publish_and_load(catalogue_b(), RUN_B)

    result = loader.load(RUN_A)  # retour au catalogue antérieur

    assert result.status == LOADED
    assert (result.inserted, result.updated, result.reactivated, result.deactivated) == (0, 2, 1, 1)
    assert [load["run_id"] for load in loads(committed_engine)] == [RUN_A, RUN_B, RUN_A]

    after = pois_by_place(committed_engine)
    reactivated = after["osm:node/3"]
    assert reactivated["id"] == original["osm:node/3"]["id"]
    assert reactivated["is_active"] is True
    assert reactivated["catalogue_load_id"] == result.catalogue_load_id
    assert {place_id: after[place_id]["rank"] for place_id in original} == {
        "osm:node/1": 1,
        "osm:node/2": 2,
        "osm:node/3": 3,
    }
    assert after["osm:node/4"]["is_active"] is False


def test_protected_columns_survive_update_deactivation_and_reactivation(
    loader: Loader, committed_engine: Engine
) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    execute(
        committed_engine,
        "UPDATE pois SET popularity_score = 0.5, curation_status = 'reviewed', "
        "embedding = array_fill(0.25::real, ARRAY[384]) WHERE place_id = ANY(:ids)",
        ids=["osm:node/1", "osm:node/3"],
    )
    watched = ("osm:node/1", "osm:node/3")
    expected = protected_values(committed_engine, watched)
    assert expected["osm:node/3"]["curation_status"] == "reviewed"

    loader.publish_and_load(catalogue_b(), RUN_B)  # node/1 mis à jour, node/3 désactivé
    assert protected_values(committed_engine, watched) == expected

    result = loader.load(RUN_A)  # node/3 réactivé
    assert result.reactivated == 1
    assert protected_values(committed_engine, watched) == expected
    rows = pois_by_place(committed_engine)
    assert rows["osm:node/3"]["is_active"] is True
    assert rows["osm:node/3"]["updated_at"] > rows["osm:node/3"]["created_at"]


def test_categories_are_upserted_by_code_and_never_deleted(
    loader: Loader, committed_engine: Engine
) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    [before] = query(committed_engine, "SELECT * FROM categories WHERE code = 'monument'")
    execute(
        committed_engine,
        "UPDATE categories SET name_fr = 'Modifié', default_duration_min = 1, "
        "default_opening_hours = NULL WHERE code = 'monument'",
    )
    execute(
        committed_engine,
        "INSERT INTO categories (code, name_fr, name_en, default_duration_min) "
        "VALUES ('legacy', 'Ancienne', 'Legacy', 30)",
    )

    loader.publish_and_load(catalogue_b(), RUN_B)

    [after] = query(committed_engine, "SELECT * FROM categories WHERE code = 'monument'")
    [expected] = [c for c in loader.plan(RUN_B).categories if c["code"] == "monument"]
    assert {key: after[key] for key in expected} == expected
    assert after["id"] == before["id"]
    assert after["created_at"] == before["created_at"]
    assert after["updated_at"] > before["updated_at"]
    codes = {row["code"] for row in query(committed_engine, "SELECT code FROM categories")}
    assert len(codes) == 10
    assert "legacy" in codes


# ---------------------------------------------------------------------------
# Lieux manuels (E, G) et itinéraires
# ---------------------------------------------------------------------------


def test_manual_place_is_never_deactivated(loader: Loader, committed_engine: Engine) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    manual_id = insert_manual(committed_engine, "manual:riad", rank=1000)
    [before] = query(committed_engine, "SELECT * FROM pois WHERE id = :id", id=manual_id)

    result = loader.publish_and_load(catalogue_b(), RUN_B)

    assert result.deactivated == 1  # node/3 seulement, jamais le lieu manuel
    [after] = query(committed_engine, "SELECT * FROM pois WHERE id = :id", id=manual_id)
    assert after == before


def test_manual_place_with_catalogue_place_id_refuses_the_load(
    loader: Loader, committed_engine: Engine
) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    insert_manual(committed_engine, "osm:node/4", rank=1000)  # node/4 figure dans le catalogue B
    execute(committed_engine, "UPDATE categories SET name_fr = 'Modifié' WHERE code = 'museum'")
    before = snapshot(committed_engine)

    loader.publish(catalogue_b(), RUN_B)
    with pytest.raises(LoadError) as error:
        loader.load(RUN_B)

    assert error.value.step == "lieux manuels"
    assert "osm:node/4" in str(error.value)
    assert snapshot(committed_engine) == before  # ni catégorie, ni catalogue_loads, ni lieu


def test_place_used_by_an_itinerary_is_deactivated_not_deleted(
    loader: Loader, committed_engine: Engine
) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    poi_id = pois_by_place(committed_engine)["osm:node/3"]["id"]
    insert_itinerary(committed_engine, poi_id)
    itineraries = {
        table: query(committed_engine, f"SELECT * FROM {table} ORDER BY 1")
        for table in ("itineraries", "itinerary_stops")
    }

    result = loader.publish_and_load(catalogue_b(), RUN_B)

    assert result.deactivated == 1
    for table, rows in itineraries.items():
        assert query(committed_engine, f"SELECT * FROM {table} ORDER BY 1") == rows
    removed = pois_by_place(committed_engine)["osm:node/3"]
    assert removed["id"] == poi_id
    assert removed["is_active"] is False
    assert removed["enriched"]["selection"] == {
        "rank": 3,
        "rank_in_category": 3,
        "phase": "target",
    }


# ---------------------------------------------------------------------------
# Rollback
# ---------------------------------------------------------------------------


def test_duplicate_rank_at_commit_rolls_back_everything(
    loader: Loader, committed_engine: Engine
) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    insert_manual(committed_engine, "manual:riad", rank=4)  # rang que prend node/4 dans C
    before = snapshot(committed_engine)

    loader.publish(catalogue_c(), RUN_C)
    with pytest.raises(LoadError) as error:
        loader.load(RUN_C)

    assert error.value.step == "validation"  # refus au COMMIT, pas à l'instruction
    assert "uq_pois_rank" in str(error.value)
    assert snapshot(committed_engine) == before


@pytest.mark.parametrize("step", ["upsert_pois", "deactivate_missing", "finish_catalogue_load"])
def test_failure_during_load_rolls_back_everything(
    loader: Loader, committed_engine: Engine, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    loader.publish_and_load(catalogue_a(), RUN_A)
    execute(committed_engine, "UPDATE categories SET name_fr = 'Modifié' WHERE code = 'museum'")
    before = snapshot(committed_engine)
    original = getattr(service, step)

    def failing(*args: Any) -> Any:
        original(*args)  # l'étape a réellement écrit dans la transaction
        raise RuntimeError("panne simulée")

    monkeypatch.setattr(service, step, failing)
    loader.publish(catalogue_b(), RUN_B)
    with pytest.raises(RuntimeError, match="panne simulée"):
        loader.load(RUN_B)

    assert snapshot(committed_engine) == before


def test_invariant_violation_rolls_back_everything(
    loader: Loader, committed_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = snapshot(committed_engine)

    def wrong(connection: Connection, place_ids: list[str]) -> Classification:
        return Classification(inserted=len(place_ids) + 1, updated=0, reactivated=0)

    monkeypatch.setattr(service, "classify", wrong)
    loader.publish(catalogue_a(), RUN_A)
    with pytest.raises(LoadError) as error:
        loader.load(RUN_A)

    assert error.value.step == "invariant"
    assert snapshot(committed_engine) == before


@pytest.mark.parametrize("problem", ["missing_run", "mapping"])
def test_refused_publication_opens_no_connection(
    loader: Loader, committed_engine: Engine, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    def forbidden(url: str) -> Engine:
        raise AssertionError("aucune connexion ne doit être ouverte")

    monkeypatch.setattr(service, "build_engine", forbidden)
    places = catalogue_a()
    places[0]["values"]["cost_mad"]["value"] = 12.345  # trois décimales : refus de E6.2
    loader.publish(places, RUN_A)

    if problem == "missing_run":
        with pytest.raises(LoadInputError):
            loader.load(RUN_B)
    else:
        with pytest.raises(LoadMappingError):
            loader.load(RUN_A)
    assert scalar(committed_engine, "SELECT count(*) FROM catalogue_loads") == 0


# ---------------------------------------------------------------------------
# Concurrence et isolation (A, B)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("isolation", "seen"), [("READ COMMITTED", 1), ("REPEATABLE READ", 0)])
def test_isolation_decides_whether_lock_waiter_sees_previous_commit(
    committed_engine: Engine, isolation: str, seen: int
) -> None:
    """Témoin PostgreSQL de la décision B : une transaction qui attend le verrou ne voit la ligne
    validée pendant son attente qu'en READ COMMITTED."""

    def waiter() -> int:
        connection = committed_engine.connect().execution_options(isolation_level=isolation)
        with connection, connection.begin():
            acquire_lock(connection)
            return connection.execute(text("SELECT count(*) FROM catalogue_loads")).scalar()

    with held_lock(committed_engine) as first:
        worker = Worker(waiter)
        worker.start()
        wait_for_waiters(committed_engine, 1)
        first.execute(
            text(
                "INSERT INTO catalogue_loads (run_id, catalogue_sha256, enriched_sha256, "
                "curation_sha256, categories_sha256, places_count) "
                "VALUES (:run_id, :sha, :sha, :sha, :sha, 0)"
            ),
            {"run_id": RUN_A, "sha": "a" * 64},
        )
        first.commit()  # libère le verrou après avoir validé la ligne

    assert worker.outcome() == seen


@pytest.mark.parametrize("server_default", ["read committed", "repeatable read"])
def test_concurrent_loads_of_same_catalogue_give_one_load(
    loader: Loader, committed_engine: Engine, test_db_url: str, server_default: str
) -> None:
    """Le second chargement attend le verrou, puis voit la ligne catalogue_loads validée par le
    premier : « déjà chargé ». Avec des transactions REPEATABLE READ par défaut côté serveur, le
    résultat est le même parce que le service impose READ COMMITTED (décision B)."""
    url = test_db_url if server_default == "read committed" else repeatable_read_url(test_db_url)
    probe = create_engine(url)
    try:
        with probe.connect() as connection:
            isolation = connection.execute(text("SHOW default_transaction_isolation")).scalar()
        assert isolation == server_default
    finally:
        probe.dispose()

    loader.publish(catalogue_a(), RUN_A)
    with held_lock(committed_engine):
        workers = [Worker(lambda: loader.load(RUN_A, url=url)) for _ in range(2)]
        for worker in workers:
            worker.start()
        wait_for_waiters(committed_engine, 2)

    results = [worker.outcome() for worker in workers]
    assert sorted(result.status for result in results) == [ALREADY_LOADED, LOADED]
    assert len({result.catalogue_load_id for result in results}) == 1
    assert len(loads(committed_engine)) == 1
    assert scalar(committed_engine, "SELECT count(*) FROM pois") == 3
    assert scalar(committed_engine, "SELECT count(DISTINCT place_id) FROM pois") == 3


def test_concurrent_loads_of_different_catalogues_are_serialized(
    loader: Loader, committed_engine: Engine
) -> None:
    loader.publish(catalogue_a(), RUN_A)
    loader.publish(catalogue_b(), RUN_B)
    with held_lock(committed_engine):
        first = Worker(lambda: loader.load(RUN_A))
        first.start()
        wait_for_waiters(committed_engine, 1)
        second = Worker(lambda: loader.load(RUN_B))
        second.start()
        wait_for_waiters(committed_engine, 2)

    results = {result.run_id: result for result in (first.outcome(), second.outcome())}
    assert {result.status for result in results.values()} == {LOADED}
    history = loads(committed_engine)
    assert len(history) == 2
    # L'état final est celui du chargement validé en dernier, quel que soit l'ordre d'obtention.
    last = results[history[-1]["run_id"]]
    expected = {p["place_id"] for p in (catalogue_a() if last.run_id == RUN_A else catalogue_b())}
    active = query(committed_engine, "SELECT place_id FROM pois WHERE is_active")
    assert {row["place_id"] for row in active} == expected
    assert last.inserted + last.updated + last.reactivated == 3
    assert last.deactivated == 1


# ---------------------------------------------------------------------------
# Requêtes spatiales et index
# ---------------------------------------------------------------------------


def test_spatial_and_category_queries_use_the_indexes(
    loader: Loader, committed_engine: Engine
) -> None:
    places = catalogue_a()
    places[1]["coordinates"].update(lat=31.6237005, lon=-7.9939441)  # ~600 m de node/1
    places[2]["coordinates"].update(lat=31.65, lon=-8.02)  # plusieurs kilomètres
    loader.publish_and_load(places, RUN_A)
    origin = places[0]["coordinates"]

    near = (
        "SELECT place_id FROM pois WHERE ST_DWithin(geom, "
        "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, :radius) ORDER BY place_id"
    )
    by_category = (
        "SELECT p.place_id FROM pois p WHERE p.category_id = "
        "(SELECT id FROM categories WHERE code = :code) AND p.is_active"
    )
    params = {"lon": origin["lon"], "lat": origin["lat"]}
    assert [r["place_id"] for r in query(committed_engine, near, radius=100, **params)] == [
        "osm:node/1"
    ]
    assert [r["place_id"] for r in query(committed_engine, near, radius=1000, **params)] == [
        "osm:node/1",
        "osm:node/2",
    ]
    assert [r["place_id"] for r in query(committed_engine, by_category, code="museum")] == [
        "osm:node/2"
    ]

    with committed_engine.connect() as connection, connection.begin():
        connection.execute(text("SET LOCAL enable_seqscan = off"))
        spatial_plan = connection.execute(
            text(f"EXPLAIN {near}"), {**params, "radius": 100}
        ).scalars()
        assert "idx_pois_geom" in "\n".join(spatial_plan)
        category_plan = connection.execute(
            text(f"EXPLAIN {by_category}"), {"code": "museum"}
        ).scalars()
        assert "ix_pois_category_id" in "\n".join(category_plan)
