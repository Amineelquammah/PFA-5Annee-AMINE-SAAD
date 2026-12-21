"""Encodeur de textes : Sentence Transformers, chargé une seule fois et depuis le cache local.

L'API n'autorise jamais le téléchargement (`local_files_only=True`) : si le modèle n'est pas dans
le cache, l'encodeur est indisponible et la recommandation passe en mode de repli. Le
téléchargement initial est fait par `python -m app.recommendation.embed`.
"""

import logging
import os
import threading
from pathlib import Path
from typing import Protocol

import numpy as np

from app.core.config import get_settings

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 384


class Encoder(Protocol):
    name: str

    def encode(self, texts: list[str]) -> np.ndarray:
        """Vecteurs normalisés (norme 1), forme (len(texts), EMBEDDING_DIM), float32."""
        ...


class SentenceTransformerEncoder:
    def __init__(self, model_name: str, cache_dir: Path, *, allow_download: bool) -> None:
        from sentence_transformers import SentenceTransformer

        self.name = model_name
        self._model = SentenceTransformer(
            model_name,
            cache_folder=str(cache_dir),
            local_files_only=not allow_download,
            device="cpu",
        )

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = self._model.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False
        )
        return np.asarray(vectors, dtype=np.float32)


def model_cache_dir() -> Path:
    path = Path(get_settings().model_cache_dir)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[2] / path
    return path


def load_encoder(*, allow_download: bool = False) -> Encoder:
    settings = get_settings()
    if not allow_download:
        # Aucun appel réseau vers Hugging Face : lecture du cache uniquement.
        os.environ["HF_HUB_OFFLINE"] = "1"
    return SentenceTransformerEncoder(
        settings.embedding_model, model_cache_dir(), allow_download=allow_download
    )


_lock = threading.Lock()
_state: dict[str, Encoder | None] = {}


def get_encoder() -> Encoder | None:
    """Encodeur partagé par l'API ; None (mémorisé) si le modèle est indisponible."""
    with _lock:
        if "encoder" not in _state:
            try:
                _state["encoder"] = load_encoder(allow_download=False)
            except Exception:  # modèle absent du cache, dépendance manquante, fichier corrompu
                logger.warning("Modèle d'embeddings indisponible : recommandations en mode repli")
                _state["encoder"] = None
        return _state["encoder"]


def reset_encoder() -> None:
    with _lock:
        _state.clear()
