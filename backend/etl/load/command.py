"""Sous-commande `python -m etl load` (docs/adr/007, section 7 et amendement E6.4).

Importé par etl/cli.py au moment de l'appel seulement (E4-5) : les autres commandes n'importent ni
SQLAlchemy ni app.core.database. Le service est lui-même importé à l'appel, car l'import de
app.core.database crée un moteur à partir de DATABASE_URL (une URL invalide y échoue déjà).

La base est celle de DATABASE_URL (E4-3). Le résumé l'indique par son nom, son hôte et son port ;
l'utilisateur, le mot de passe et l'URL complète ne sont jamais affichés, ni sur stdout ni sur
stderr (E4-2, E4-6).

Codes de sortie (E4-1) : 0 catalogue chargé ou déjà chargé ; 1 configuration invalide (etl/cli.py),
publication introuvable ou invalide, conversion impossible, échec du chargement (transaction
annulée) ou erreur de base de données ; 2 commande mal utilisée (argparse). Toute autre exception
n'est pas interceptée : un bogue reste visible avec sa trace (E4-6).
"""

from __future__ import annotations

import argparse
import re
import sys
from typing import TYPE_CHECKING

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

from app.core.config import get_settings
from etl.load.mapping import LoadMappingError
from etl.load.reader import LoadInputError
from etl.settings import EtlConfig

if TYPE_CHECKING:
    from etl.load.service import LoadResult

MASK = "***"


def run_load_command(config: EtlConfig, args: argparse.Namespace) -> int:
    raw_url = get_settings().database_url
    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        # Message fixe : l'URL et le détail de l'erreur (qui peut la citer) ne sont pas affichés.
        return _fail("base de données : DATABASE_URL mal formée")

    try:
        from etl.load.service import LoadError, run_load
    except SQLAlchemyError as exc:  # moteur de app.core.database (pilote introuvable…)
        return _fail(f"base de données : {redact(_first_line(exc), raw_url, url)}")

    try:
        result = run_load(config, run=args.run)
    except (LoadInputError, LoadMappingError) as exc:
        return _fail(str(exc))
    except LoadError as exc:
        return _fail(redact(str(exc), raw_url, url))
    except SQLAlchemyError as exc:  # hors des étapes du service (création du moteur)
        return _fail(f"base de données : {redact(_first_line(exc), raw_url, url)}")

    print(format_load_report(result, database_label(url)))
    return 0


def _fail(message: str) -> int:
    print(f"Erreur : {message}", file=sys.stderr)
    return 1


def _first_line(exc: SQLAlchemyError) -> str:
    origin = getattr(exc, "orig", None) or exc
    lines = str(origin).strip().splitlines()
    return lines[0] if lines else type(exc).__name__


def redact(message: str, raw_url: str, url: URL) -> str:
    """Retire d'un message l'URL de la base, son mot de passe et son utilisateur.

    PostgreSQL cite l'utilisateur dans ses refus d'authentification
    (`password authentication failed for user "…"`) : il est masqué comme un mot entier.
    """
    candidates = {
        raw_url,
        url.render_as_string(hide_password=False),
        url.render_as_string(hide_password=True),
    }
    for candidate in sorted(candidates, key=len, reverse=True):
        message = message.replace(candidate, MASK)
    if url.password:
        message = message.replace(str(url.password), MASK)
    if url.username:
        message = re.sub(rf"(?<!\w){re.escape(url.username)}(?!\w)", MASK, message)
    return message


def database_label(url: URL) -> str:
    """`tourisme_test (db:5432)` : nom, hôte et port ; port omis s'il est absent de l'URL."""
    if not url.host:
        return f"{url.database}"
    location = url.host if url.port is None else f"{url.host}:{url.port}"
    return f"{url.database} ({location})"


def format_load_report(result: LoadResult, database: str) -> str:
    from etl.load.service import ALREADY_LOADED

    lines = [
        f"Chargement du catalogue de la collecte {result.run_id}",
        f"  Base : {database}",
    ]
    if result.status == ALREADY_LOADED:
        lines.append(
            f"  Catalogue déjà chargé (catalogue_loads n° {result.catalogue_load_id}) : "
            "aucune écriture"
        )
        return "\n".join(lines)
    places = result.inserted + result.updated + result.reactivated
    lines += [
        f"  Chargé : catalogue_loads n° {result.catalogue_load_id}, {places} lieux",
        f"    insérés {result.inserted}, mis à jour {result.updated}, "
        f"réactivés {result.reactivated} ; désactivés {result.deactivated}",
    ]
    return "\n".join(lines)
