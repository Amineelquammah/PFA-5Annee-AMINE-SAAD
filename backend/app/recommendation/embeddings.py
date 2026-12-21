"""Génération et stockage des embeddings des lieux dans `pois.embedding` (REAL[384], ADR 001).

Seule la colonne `embedding` est écrite, par une requête SQL explicite (pas d'ORM : `updated_at`
n'est pas modifié). Le chargeur ETL ne touche jamais cette colonne (colonnes protégées, ADR 007).
Idempotent : un lieu dont le vecteur stocké est déjà égal au vecteur calculé n'est pas réécrit.
"""

from dataclasses import dataclass
from typing import Any

import numpy as np
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.recommendation.encoder import EMBEDDING_DIM, Encoder
from app.recommendation.text import poi_text

# Tolérance de comparaison : les vecteurs sont stockés en REAL (float32).
SAME_VECTOR_ATOL = 1e-6

SELECT_POIS = text(
    """
    SELECT p.id, p.name, p.tags, p.description_text, p.embedding,
           p.enriched -> 'name' -> 'variants' AS variants,
           c.name_fr AS category_fr, c.name_en AS category_en
    FROM pois p JOIN categories c ON c.id = p.category_id
    WHERE p.is_active
    ORDER BY p.id
    """
)
UPDATE_EMBEDDING = text("UPDATE pois SET embedding = CAST(:vector AS real[]) WHERE id = :id")


@dataclass(frozen=True)
class EmbedResult:
    total: int
    updated: int
    unchanged: int


def row_text(row: Any) -> str:
    return poi_text(
        name=row.name,
        category_fr=row.category_fr,
        category_en=row.category_en,
        tags=row.tags,
        description=row.description_text,
        name_variants=row.variants,
    )


def validate_vectors(vectors: np.ndarray, count: int) -> None:
    if vectors.shape != (count, EMBEDDING_DIM):
        raise ValueError(f"forme des vecteurs {vectors.shape}, attendu ({count}, {EMBEDDING_DIM})")
    if not np.isfinite(vectors).all():
        raise ValueError("vecteurs avec des valeurs non finies (NaN ou infini)")
    norms = np.linalg.norm(vectors, axis=1)
    if not np.allclose(norms, 1.0, atol=1e-3):
        raise ValueError("vecteurs non normalisés")


def embed_active_pois(connection: Connection, encoder: Encoder) -> EmbedResult:
    """Calcule et écrit les vecteurs des lieux actifs, dans la transaction de `connection`."""
    rows = connection.execute(SELECT_POIS).all()
    if not rows:
        return EmbedResult(0, 0, 0)
    vectors = encoder.encode([row_text(row) for row in rows])
    validate_vectors(vectors, len(rows))
    updated = 0
    for row, vector in zip(rows, vectors, strict=True):
        current = row.embedding
        if (
            current is not None
            and len(current) == EMBEDDING_DIM
            and np.allclose(np.asarray(current, dtype=np.float32), vector, atol=SAME_VECTOR_ATOL)
        ):
            continue
        connection.execute(UPDATE_EMBEDDING, {"id": row.id, "vector": vector.tolist()})
        updated += 1
    return EmbedResult(total=len(rows), updated=updated, unchanged=len(rows) - updated)


def load_matrix(connection: Connection) -> tuple[list[int], np.ndarray]:
    """Identifiants et matrice (n, 384) des lieux actifs qui ont un vecteur valide."""
    rows = connection.execute(
        text("SELECT id, embedding FROM pois WHERE is_active AND embedding IS NOT NULL ORDER BY id")
    ).all()
    ids: list[int] = []
    vectors: list[list[float]] = []
    for row in rows:
        if len(row.embedding) == EMBEDDING_DIM:
            ids.append(row.id)
            vectors.append(row.embedding)
    if not ids:
        return [], np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return ids, matrix / norms
