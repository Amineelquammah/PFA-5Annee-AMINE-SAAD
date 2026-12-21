"""Commande : python -m app.recommendation.embed [--offline]

Calcule les embeddings des lieux actifs et les écrit dans `pois.embedding` de la base de
DATABASE_URL, en une seule transaction, vérifiée avant validation (nombre, dimension 384, valeurs
finies). Rejouable : les vecteurs inchangés ne sont pas réécrits. Le modèle est téléchargé dans le
cache local s'il est absent, sauf avec --offline.
"""

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.recommendation.embeddings import embed_active_pois
from app.recommendation.encoder import EMBEDDING_DIM, load_encoder

CHECK_SQL = text(
    """
    SELECT count(*) FILTER (WHERE is_active) AS active,
           count(*) FILTER (WHERE is_active AND array_length(embedding, 1) = :dim
                            AND NOT embedding && ARRAY['NaN', 'Infinity', '-Infinity']::real[])
               AS valid
    FROM pois
    """
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.recommendation.embed")
    parser.add_argument("--offline", action="store_true", help="ne jamais télécharger le modèle")
    args = parser.parse_args(argv)

    settings = get_settings()
    url = make_url(settings.database_url)
    print(f"Base : {url.database} ({url.host}:{url.port})")
    print(f"Modèle : {settings.embedding_model}")
    encoder = load_encoder(allow_download=not args.offline)

    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            result = embed_active_pois(connection, encoder)
            check = connection.execute(CHECK_SQL, {"dim": EMBEDDING_DIM}).one()
            if check.valid != check.active:
                raise RuntimeError(
                    f"vérification refusée : {check.valid} vecteurs valides pour "
                    f"{check.active} lieux actifs (transaction annulée)"
                )
    except Exception as error:  # la transaction est annulée par engine.begin()
        print(f"Erreur : {error}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    print(
        f"Embeddings : {result.total} lieux actifs, {result.updated} écrits, "
        f"{result.unchanged} inchangés ; {check.valid}/{check.active} vecteurs valides "
        f"(dimension {EMBEDDING_DIM})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
