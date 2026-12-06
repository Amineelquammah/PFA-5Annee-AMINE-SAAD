"""Client HTTP Overpass : nouvelles tentatives, serveur de secours et contrôle strict des réponses.

Politique (pour chaque serveur, dans l'ordre de pipeline.yaml) :
  - 429 / 502 / 503 / 504, délai dépassé, erreur réseau, réponse 200 invalide
      -> nouvelle tentative après min(backoff_initial × 2^n, backoff_max) secondes,
         ou après la durée demandée par l'en-tête Retry-After si elle est plus longue ;
  - 400 (requête invalide) -> arrêt immédiat : changer de serveur ne servirait à rien ;
  - autre code (ex. 406)   -> passage au serveur suivant ;
  - tous les serveurs épuisés -> OverpassUnavailableError avec le détail des tentatives.

Une réponse 200 n'est acceptée que si elle est complète (voir validate_payload). Overpass peut
renvoyer 200 avec des données PARTIELLES et un champ "remark" (délai dépassé, mémoire épuisée) :
une telle réponse est refusée et la requête est retentée.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from etl.settings import OverpassSettings

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({429, 502, 503, 504})
MAX_RETRY_AFTER_S = 600.0  # garde-fou contre un Retry-After aberrant


class OverpassError(Exception):
    """Erreur de collecte Overpass."""


class OverpassQueryError(OverpassError):
    """Requête refusée (HTTP 400) : erreur de syntaxe, inutile de réessayer."""


class InvalidOverpassResponse(OverpassError):
    """Réponse 200 incomplète, en erreur ou illisible (jamais sauvegardée)."""


@dataclass(frozen=True)
class Attempt:
    endpoint: str
    number: int
    outcome: str


class OverpassUnavailableError(OverpassError):
    """Tous les serveurs ont échoué après toutes les tentatives autorisées."""

    def __init__(self, attempts: list[Attempt]) -> None:
        self.attempts = tuple(attempts)
        detail = "; ".join(f"{a.endpoint} #{a.number} : {a.outcome}" for a in self.attempts)
        count = len(self.attempts)
        super().__init__(f"Overpass indisponible après {count} tentative(s) ({detail})")


@dataclass(frozen=True)
class OverpassResponse:
    """Réponse validée. `body` contient les octets EXACTS reçus, sauvegardés tels quels."""

    endpoint: str
    body: bytes
    data: dict[str, Any]

    @property
    def element_count(self) -> int:
        return len(self.data["elements"])

    @property
    def osm_base_timestamp(self) -> str:
        return self.data["osm3s"]["timestamp_osm_base"]


def validate_payload(body: bytes, content_type: str | None) -> dict[str, Any]:
    """Vérifie qu'une réponse 200 est un résultat Overpass COMPLET ; lève sinon."""
    if "json" not in (content_type or "").lower():
        raise InvalidOverpassResponse(f"contenu non JSON ({content_type or 'type inconnu'})")
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise InvalidOverpassResponse("JSON illisible ou tronqué") from None
    if not isinstance(data, dict):
        raise InvalidOverpassResponse("JSON inattendu (objet attendu)")
    if "remark" in data:
        remark = " ".join(str(data["remark"]).split())[:200]
        raise InvalidOverpassResponse(f"réponse partielle ou en erreur (remark : {remark})")
    if not isinstance(data.get("elements"), list):
        raise InvalidOverpassResponse("champ 'elements' absent")
    osm3s = data.get("osm3s")
    if not isinstance(osm3s, dict) or not osm3s.get("timestamp_osm_base"):
        raise InvalidOverpassResponse("métadonnées 'osm3s.timestamp_osm_base' absentes")
    return data


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None  # format date HTTP non géré : on garde le délai calculé
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_S)


class OverpassClient:
    def __init__(
        self,
        settings: OverpassSettings,
        http: httpx.Client,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._http = http
        self._sleep = sleep  # injectable : les tests vérifient les délais sans attendre

    def backoff_delay(self, attempt: int, retry_after: float | None = None) -> float:
        computed = min(
            self._settings.backoff_initial_s * 2 ** (attempt - 1), self._settings.backoff_max_s
        )
        return max(computed, retry_after) if retry_after is not None else computed

    def fetch(self, query: str) -> OverpassResponse:
        settings = self._settings
        attempts: list[Attempt] = []
        max_attempts = settings.max_retries + 1

        for endpoint in settings.endpoints:
            for number in range(1, max_attempts + 1):
                retry_after: float | None = None
                try:
                    response = self._http.post(
                        endpoint,
                        data={"data": query},
                        headers={"User-Agent": settings.user_agent},
                    )
                except httpx.TimeoutException:
                    outcome = "délai dépassé"
                except httpx.TransportError as exc:
                    outcome = f"erreur réseau ({type(exc).__name__})"
                else:
                    status = response.status_code
                    if status == 200:
                        try:
                            data = validate_payload(
                                response.content, response.headers.get("content-type")
                            )
                        except InvalidOverpassResponse as exc:
                            outcome = str(exc)
                        else:
                            return OverpassResponse(endpoint, response.content, data)
                    elif status == 400:
                        raise OverpassQueryError(
                            f"requête refusée par {endpoint} (HTTP 400) : {response.text[:300]}"
                        )
                    elif status in RETRYABLE_STATUS:
                        outcome = f"HTTP {status}"
                        retry_after = _parse_retry_after(response.headers.get("retry-after"))
                    else:
                        attempts.append(Attempt(endpoint, number, f"HTTP {status} (non réessayé)"))
                        logger.warning("%s : HTTP %s, passage au serveur suivant", endpoint, status)
                        break

                attempts.append(Attempt(endpoint, number, outcome))
                if number < max_attempts:
                    delay = self.backoff_delay(number, retry_after)
                    logger.warning(
                        "%s : tentative %d/%d échouée (%s), nouvel essai dans %.0f s",
                        endpoint,
                        number,
                        max_attempts,
                        outcome,
                        delay,
                    )
                    self._sleep(delay)
                else:
                    logger.warning("%s : %d tentatives échouées (%s)", endpoint, number, outcome)

        raise OverpassUnavailableError(attempts)


@contextmanager
def open_overpass_client(settings: OverpassSettings) -> Iterator[OverpassClient]:
    """Client prêt à l'emploi ; la connexion HTTP est fermée à la sortie du bloc `with`."""
    # Délai HTTP un peu supérieur au délai de la requête Overpass, pour laisser au serveur
    # le temps de répondre lui-même "délai dépassé".
    timeout = httpx.Timeout(settings.query_timeout_s + 30, connect=15)
    with httpx.Client(timeout=timeout, headers={"User-Agent": settings.user_agent}) as http:
        yield OverpassClient(settings, http)
