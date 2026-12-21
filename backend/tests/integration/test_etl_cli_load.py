"""E6.4 : sous-commande `python -m etl load` (docs/adr/007, section 7 et amendement E6.4).

Base `tourisme_test` exclusivement (E4-4) : une fixture automatique fait pointer DATABASE_URL
(Settings.database_url) vers TEST_DATABASE_URL et échoue si ce n'est pas le cas. Aucun test ne
lance `load` dans un sous-processus, qui hériterait de DATABASE_URL ; les seuls sous-processus
exécutent `import etl.cli` ou d'autres commandes, avec une DATABASE_URL délibérément invalide.

Les publications E5.7 sont générées dans tmp_path (tests.unit.load_helpers) ; backend/data n'est
jamais lu. Le chargement lui-même (transaction, verrou, rollback, concurrence) est couvert par
tests/integration/test_load_service.py ; ici, la commande : arguments, résumé, codes de sortie,
messages d'erreur et absence de toute donnée d'identification dans les sorties.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url

from app.core.config import get_settings
from etl.cli import main
from etl.load import command, service
from etl.settings import EtlConfig
from tests.integration.test_load_service import (
    RUN_A,
    RUN_B,
    RUN_C,
    catalogue_a,
    catalogue_b,
    catalogue_c,
    insert_manual,
    snapshot,
)
from tests.unit.load_helpers import copy_config, write_publication

BACKEND_DIR = Path(__file__).resolve().parents[2]
USER = "usr_e64_secret"
PASSWORD = "Pw-E64-tres-secret"
MALFORMED_URLS = {
    "texte": f"pas une url {USER} {PASSWORD}",
    "port": f"postgresql+psycopg://{USER}:{PASSWORD}@db:pasunport/tourisme_test",
}
UNKNOWN_DRIVER_URL = f"postgresql+pilote_inconnu://{USER}:{PASSWORD}@db:5432/tourisme_test"
BAD_DATABASE_URL = f"pas une url {USER} {PASSWORD}"


# ---------------------------------------------------------------------------
# Fixtures : base de test, publications, configuration
# ---------------------------------------------------------------------------


def use_database_url(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    """DATABASE_URL vue par Settings (et donc par la commande et le service)."""
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def test_database(monkeypatch: pytest.MonkeyPatch, test_db_url: str) -> Iterator[str]:
    """Garde-fou E4-3/E4-4 : la commande ne peut viser que tourisme_test."""
    original = get_settings().database_url
    use_database_url(monkeypatch, test_db_url)
    effective = get_settings().database_url
    assert effective == test_db_url
    assert make_url(effective).database != make_url(original).database
    try:
        yield effective
    finally:
        get_settings.cache_clear()  # Settings relues avec l'environnement restauré


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> EtlConfig:
    directory = tmp_path / "processed"
    monkeypatch.setattr(EtlConfig, "processed_dir", property(lambda self: directory))
    return copy_config(tmp_path)


@pytest.fixture
def no_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Publication refusée avant toute connexion : créer un moteur est une erreur du test."""

    def forbidden(url: str) -> Engine:
        raise AssertionError("aucune connexion ne doit être ouverte")

    monkeypatch.setattr(service, "build_engine", forbidden)


def publish(config: EtlConfig, places: list[dict[str, Any]], run_id: str) -> Path:
    return write_publication(config.processed_dir, config, places, run_id=run_id)


def load(config: EtlConfig, *extra: str) -> int:
    return main(["load", "--config-dir", str(config.config_dir), *extra])


def count(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def expected_base(url: str) -> str:
    parsed = make_url(url)
    return f"  Base : {parsed.database} ({parsed.host}:{parsed.port})"


def assert_concise_error(err: str, prefix: str) -> None:
    assert err.startswith(prefix), err
    assert "Traceback" not in err
    for secret in (USER, PASSWORD):
        assert secret not in err


# ---------------------------------------------------------------------------
# Arguments (argparse)
# ---------------------------------------------------------------------------


def test_load_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["load", "--help"])

    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert "--run" in out
    assert "--config-dir" in out
    assert "--force" not in out
    assert "--database-url" not in out


def test_load_is_listed_in_main_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])

    assert "load" in capsys.readouterr().out


@pytest.mark.parametrize("option", ["--force", "--database-url"])
def test_unknown_option_is_a_usage_error(option: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["load", option])

    assert exc_info.value.code == 2
    assert f"unrecognized arguments: {option}" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Succès : résumé, déjà chargé (E4-1), base affichée (E4-2)
# ---------------------------------------------------------------------------


def test_first_load_prints_summary(
    config: EtlConfig,
    committed_engine: Engine,
    test_database: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    publish(config, catalogue_a(), RUN_A)

    assert load(config) == 0

    captured = capsys.readouterr()
    with committed_engine.connect() as connection:
        load_id = connection.execute(text("SELECT id FROM catalogue_loads")).scalar_one()
    assert captured.out.splitlines() == [
        f"Chargement du catalogue de la collecte {RUN_A}",
        expected_base(test_database),
        f"  Chargé : catalogue_loads n° {load_id}, 3 lieux",
        "    insérés 3, mis à jour 0, réactivés 0 ; désactivés 0",
    ]
    assert captured.err == ""
    assert count(committed_engine, "pois") == 3
    assert count(committed_engine, "catalogue_loads") == 1


def test_second_load_reports_already_loaded_with_exit_code_0(
    config: EtlConfig, committed_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    publish(config, catalogue_a(), RUN_A)
    assert load(config) == 0
    capsys.readouterr()
    before = snapshot(committed_engine)

    assert load(config) == 0

    captured = capsys.readouterr()
    assert captured.out.splitlines()[-1].startswith("  Catalogue déjà chargé (catalogue_loads n° ")
    assert captured.out.endswith(") : aucune écriture\n")
    assert captured.err == ""
    assert snapshot(committed_engine) == before


def test_latest_and_explicit_run(
    config: EtlConfig, committed_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    publish(config, catalogue_a(), RUN_A)
    publish(config, catalogue_b(), RUN_B)

    assert load(config, "--run", RUN_A) == 0
    assert f"collecte {RUN_A}" in capsys.readouterr().out

    assert load(config) == 0  # latest : RUN_B, plus récente
    out = capsys.readouterr().out
    assert f"collecte {RUN_B}" in out
    assert "    insérés 1, mis à jour 2, réactivés 0 ; désactivés 1" in out.splitlines()
    assert count(committed_engine, "catalogue_loads") == 2


def test_database_label() -> None:
    url = f"postgresql+psycopg://{USER}:{PASSWORD}@db:5432/tourisme_test"
    assert command.database_label(make_url(url)) == "tourisme_test (db:5432)"
    without_port = f"postgresql+psycopg://{USER}:{PASSWORD}@db/tourisme_test"
    assert command.database_label(make_url(without_port)) == "tourisme_test (db)"


# ---------------------------------------------------------------------------
# Publication refusée : code 1, aucune connexion
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("no_publication", "lancer d'abord `python -m etl enrich`"),
        ("invalid_run", "identifiant de collecte invalide"),
        ("unknown_run", "introuvable"),
        ("interrupted", "publication E5.7 interrompue"),
        ("mapping", "conversion impossible"),
    ],
)
def test_refused_publication_fails_without_connection(
    config: EtlConfig,
    no_connection: None,
    committed_engine: Engine,
    capsys: pytest.CaptureFixture[str],
    case: str,
    expected: str,
) -> None:
    extra: tuple[str, ...] = ()
    if case == "invalid_run":
        extra = ("--run", "hier")
    elif case == "unknown_run":
        publish(config, catalogue_a(), RUN_A)
        extra = ("--run", RUN_B)
    elif case == "interrupted":
        (publish(config, catalogue_a(), RUN_A) / ".enriched.staging").mkdir()
    elif case == "mapping":
        places = catalogue_a()
        places[0]["values"]["cost_mad"]["value"] = 12.345  # trois décimales : refus de E6.2
        publish(config, places, RUN_A)

    assert load(config, *extra) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert_concise_error(captured.err, "Erreur : ")
    assert expected in captured.err
    assert count(committed_engine, "catalogue_loads") == 0


def test_invalid_config_dir_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["load", "--config-dir", str(tmp_path / "absent")]) == 1
    assert capsys.readouterr().err.startswith("Configuration invalide :")


# ---------------------------------------------------------------------------
# Échec du chargement (LoadError) : code 1, base inchangée
# ---------------------------------------------------------------------------


def test_manual_place_collision_fails(
    config: EtlConfig, committed_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    publish(config, catalogue_a(), RUN_A)
    assert load(config) == 0
    insert_manual(committed_engine, "osm:node/4", rank=1000)
    before = snapshot(committed_engine)
    publish(config, catalogue_b(), RUN_B)
    capsys.readouterr()

    assert load(config, "--run", RUN_B) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert_concise_error(captured.err, "Erreur : lieux manuels : ")
    assert "osm:node/4" in captured.err
    assert snapshot(committed_engine) == before


def test_duplicate_rank_at_commit_fails(
    config: EtlConfig, committed_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    publish(config, catalogue_a(), RUN_A)
    assert load(config) == 0
    insert_manual(committed_engine, "manual:riad", rank=4)
    before = snapshot(committed_engine)
    publish(config, catalogue_c(), RUN_C)
    capsys.readouterr()

    assert load(config, "--run", RUN_C) == 1

    err = capsys.readouterr().err
    assert_concise_error(err, "Erreur : validation : ")
    assert "uq_pois_rank" in err
    assert snapshot(committed_engine) == before


# ---------------------------------------------------------------------------
# Erreurs de base de données : message concis, jamais d'identifiants (E4-2, E4-6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["real_user", "unknown_user"])
def test_authentication_failure_hides_user_and_password(
    config: EtlConfig,
    monkeypatch: pytest.MonkeyPatch,
    committed_engine: Engine,
    test_database: str,
    capsys: pytest.CaptureFixture[str],
    who: str,
) -> None:
    """PostgreSQL cite l'utilisateur refusé (`for user "…"`) : il est masqué."""
    url = make_url(test_database).set(password=PASSWORD)
    if who == "unknown_user":
        url = url.set(username=USER)
    user = url.username
    rendered = url.render_as_string(hide_password=False)
    use_database_url(monkeypatch, rendered)
    publish(config, catalogue_a(), RUN_A)

    assert load(config) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert_concise_error(captured.err, "Erreur : connexion : ")
    assert 'authentication failed for user "***"' in captured.err
    assert f'"{user}"' not in captured.err
    assert rendered not in captured.err
    assert PASSWORD not in captured.err
    assert count(committed_engine, "catalogue_loads") == 0


def test_unreachable_server_fails(
    config: EtlConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_database_url(monkeypatch, f"postgresql+psycopg://{USER}:{PASSWORD}@127.0.0.1:1/x")
    publish(config, catalogue_a(), RUN_A)

    assert load(config) == 1

    err = capsys.readouterr().err
    assert_concise_error(err, "Erreur : connexion : ")
    assert "Connection refused" in err


@pytest.mark.parametrize("url", MALFORMED_URLS.values(), ids=MALFORMED_URLS.keys())
def test_malformed_database_url_fails(
    config: EtlConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], url: str
) -> None:
    use_database_url(monkeypatch, url)
    publish(config, catalogue_a(), RUN_A)

    assert load(config) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Erreur : base de données : DATABASE_URL mal formée\n"


def test_unknown_driver_at_engine_creation_fails(
    config: EtlConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """SQLAlchemyError hors LoadError : levée par build_engine, avant toute étape du service."""
    use_database_url(monkeypatch, UNKNOWN_DRIVER_URL)
    publish(config, catalogue_a(), RUN_A)

    assert load(config) == 1

    err = capsys.readouterr().err
    assert_concise_error(err, "Erreur : base de données : ")
    assert "pilote_inconnu" in err
    assert "tourisme_test" not in err  # ni URL ni base


def test_unknown_driver_at_service_import_fails(
    config: EtlConfig, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Premier import du service (cas d'un nouveau processus) : app.core.database crée son moteur
    dès l'import et échoue ; les modules d'origine sont restaurés par monkeypatch."""
    monkeypatch.delitem(sys.modules, "etl.load.service")
    monkeypatch.delitem(sys.modules, "app.core.database")
    use_database_url(monkeypatch, UNKNOWN_DRIVER_URL)

    assert load(config) == 1

    err = capsys.readouterr().err
    assert_concise_error(err, "Erreur : base de données : ")
    assert "pilote_inconnu" in err


def test_redact_removes_url_user_and_password() -> None:
    raw = f"postgresql+psycopg://{USER}:{PASSWORD}@db:5432/tourisme_test"
    url = make_url(raw)
    message = (
        f"{raw} ; {url.render_as_string(hide_password=True)} ; mot de passe {PASSWORD} ; "
        f'password authentication failed for user "{USER}" ; {USER}_suffixe conservé'
    )

    redacted = command.redact(message, raw, url)

    assert redacted == (
        '*** ; *** ; mot de passe *** ; password authentication failed for user "***" ; '
        f"{USER}_suffixe conservé"
    )


def test_unexpected_errors_are_not_hidden(
    config: EtlConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def bug(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("bogue")

    monkeypatch.setattr(service, "run_load", bug)
    publish(config, catalogue_a(), RUN_A)

    with pytest.raises(RuntimeError, match="bogue"):
        load(config)


# ---------------------------------------------------------------------------
# Import différé (E4-5) : les autres commandes ne dépendent pas de la base
# ---------------------------------------------------------------------------


def run_python(*args: str) -> subprocess.CompletedProcess[str]:
    """Nouveau processus avec une DATABASE_URL délibérément invalide (jamais `load`)."""
    env = {**os.environ, "DATABASE_URL": BAD_DATABASE_URL}
    return subprocess.run(
        [sys.executable, *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_importing_cli_loads_no_database_module() -> None:
    modules = ("sqlalchemy", "app.models", "app.core.database", "etl.load.command")
    result = run_python(
        "-c",
        f"import sys, etl.cli; print([m for m in {modules!r} if m in sys.modules])",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


@pytest.mark.parametrize(
    "args",
    [
        ["config"],
        ["--help"],
        ["extract", "--help"],
        ["transform", "--help"],
        ["hours", "--help"],
        ["enrich", "--help"],
    ],
    ids=lambda args: " ".join(args),
)
def test_other_commands_work_with_malformed_database_url(args: list[str]) -> None:
    result = run_python("-m", "etl", *args)

    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr
