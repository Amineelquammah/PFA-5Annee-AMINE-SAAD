"""E5.7 : publication groupée des trois fichiers de sortie (docs/adr/006, « Sorties »).

data/processed/<run_id>/
├── enriched/             publication active : places_enriched.json, catalogue.json,
│                         selection_report.json
├── .enriched.staging/    nouvelle publication en préparation
└── .enriched.previous/   sauvegarde de l'ancienne publication, le temps du remplacement

Le module reçoit des contenus déjà sérialisés (bytes) et ne connaît aucune règle métier.

Publication (publish_outputs) :
1. reprise d'une publication interrompue (recover_publication) ;
2. staging vide ; écriture des trois fichiers par atomic_write_bytes (fsync puis os.replace) ;
3. relecture et comparaison des SHA-256 ; aucun fichier ne reste ouvert ;
4. enriched/ -> .enriched.previous/ (si enriched/ existe) ;
5. .enriched.staging/ -> enriched/ ; en cas d'échec, restauration de la sauvegarde ;
6. relecture des fichiers publiés ; en cas d'écart, retour à l'ancienne publication ;
7. suppression de la sauvegarde ; un échec n'est qu'un avertissement.

Garantie : enriched/ contient l'ancien jeu complet ou le nouveau jeu complet, ou n'existe pas
(entre les étapes 4 et 5) ; jamais un mélange des deux. La sauvegarde n'est supprimée que
lorsque la nouvelle publication est vérifiée ; si sa restauration échoue, elle est conservée et
l'erreur donne son chemin.

Hypothèses et limites :
- une seule publication à la fois par collecte (aucun verrou) ; un staging trouvé au démarrage
  est donc un reste d'exécution interrompue ;
- les renommages de dossiers sont atomiques sur le même système de fichiers. Sur le montage
  Windows (9p/drvfs) du conteneur, un renommage est refusé (EACCES) si un fichier du dossier est
  ouvert par un programme ; un dossier ne peut pas en remplacer un autre non vide (ENOTEMPTY),
  d'où la sauvegarde intermédiaire (test réel de la tâche 1 d'E5.7) ;
- les dossiers ne sont pas synchronisés (fsync) : après une coupure de courant, le dernier
  renommage peut être perdu ; la reprise ramène alors à un état cohérent.
"""

from __future__ import annotations

import errno
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from etl.extract.raw_store import atomic_write_bytes, sha256_bytes

OUTPUT_SUBDIR = "enriched"
STAGING_SUBDIR = ".enriched.staging"
PREVIOUS_SUBDIR = ".enriched.previous"
PLACES_ENRICHED_FILE = "places_enriched.json"
CATALOGUE_FILE = "catalogue.json"
SELECTION_REPORT_FILE = "selection_report.json"
OUTPUT_FILES = (PLACES_ENRICHED_FILE, CATALOGUE_FILE, SELECTION_REPORT_FILE)
BUSY_ERRNOS = frozenset({errno.EACCES, errno.EPERM, errno.EBUSY})


class PublishError(Exception):
    """Publication impossible. `recovery_path` : dossier à récupérer à la main, s'il y en a un."""

    def __init__(self, message: str, recovery_path: Path | None = None) -> None:
        super().__init__(message)
        self.recovery_path = recovery_path


@dataclass(frozen=True)
class PublishedFile:
    name: str
    sha256: str
    size: int


@dataclass(frozen=True)
class PublishResult:
    directory: Path
    files: tuple[PublishedFile, ...]  # dans l'ordre de OUTPUT_FILES
    replaced: bool  # une publication précédente a été remplacée
    recovery: tuple[str, ...]  # actions de reprise effectuées au démarrage
    warnings: tuple[str, ...]  # incidents sans effet sur la publication

    def sha256(self, name: str) -> str:
        return next(f.sha256 for f in self.files if f.name == name)


@dataclass(frozen=True)
class PublicationPaths:
    output: Path
    staging: Path
    previous: Path

    @classmethod
    def of(cls, run_dir: Path) -> PublicationPaths:
        return cls(run_dir / OUTPUT_SUBDIR, run_dir / STAGING_SUBDIR, run_dir / PREVIOUS_SUBDIR)


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------


def _describe(exc: OSError) -> str:
    name = errno.errorcode.get(exc.errno or 0, str(exc.errno))
    hint = ""
    if exc.errno in BUSY_ERRNOS:
        hint = " ; le dossier est peut-être utilisé par un autre programme (fichier ouvert)"
    return f"{name} : {exc.strerror or exc}{hint}"


def _rename(source: Path, target: Path) -> None:
    os.rename(source, target)


def _remove(directory: Path) -> None:
    shutil.rmtree(directory)


def _missing_or_invalid(directory: Path, expected: Mapping[str, bytes] | None = None) -> list[str]:
    """Problèmes d'un jeu publié : fichiers attendus absents ou, si `expected` est donné,
    empreintes différentes. Chaque fichier est lu puis fermé (Path.read_bytes)."""
    problems = []
    for name in OUTPUT_FILES:
        path = directory / name
        if not path.is_file():
            problems.append(f"{name} absent")
        elif expected is not None and sha256_bytes(path.read_bytes()) != sha256_bytes(
            expected[name]
        ):
            problems.append(f"{name} : empreinte SHA-256 différente")
    return problems


def _check_documents(documents: Mapping[str, bytes]) -> None:
    if set(documents) != set(OUTPUT_FILES):
        raise ValueError(f"fichiers attendus : {list(OUTPUT_FILES)}, reçus : {sorted(documents)}")
    if not all(isinstance(data, bytes) for data in documents.values()):
        raise ValueError("les contenus doivent être déjà sérialisés (bytes)")


def _restore(paths: PublicationPaths, cause: str) -> PublishError:
    """Remet la sauvegarde à la place de enriched/ (absent). Ne la supprime jamais."""
    try:
        _rename(paths.previous, paths.output)
    except OSError as exc:
        return PublishError(
            f"{cause}. La restauration de l'ancienne publication a échoué ({_describe(exc)}) : "
            f"elle est conservée dans {paths.previous} ; la renommer en {paths.output} pour la "
            "récupérer",
            recovery_path=paths.previous,
        )
    if paths.previous.exists() or not paths.output.is_dir():
        return PublishError(
            f"{cause}. Restauration non confirmée : vérifier {paths.output} et {paths.previous}",
            recovery_path=paths.previous if paths.previous.exists() else paths.output,
        )
    return PublishError(f"{cause}. L'ancienne publication a été restaurée dans {paths.output}")


# ---------------------------------------------------------------------------
# Reprise
# ---------------------------------------------------------------------------


def recover_publication(run_dir: Path) -> tuple[str, ...]:
    """Ramène un dossier de collecte à un état cohérent après une publication interrompue.

    - sauvegarde présente, enriched/ absent : interruption pendant le remplacement ; la
      sauvegarde est restaurée ;
    - sauvegarde et enriched/ présents : la nouvelle publication a été mise en place ; la
      sauvegarde n'est supprimée que si enriched/ contient les trois fichiers attendus, sinon
      PublishError et rien n'est supprimé ;
    - staging présent : reste d'une publication non terminée (une seule publication à la fois),
      supprimé.
    Renvoie la description des actions effectuées, dans l'ordre.
    """
    paths = PublicationPaths.of(run_dir)
    actions: list[str] = []
    if paths.previous.exists():
        if not paths.output.exists():
            try:
                _rename(paths.previous, paths.output)
            except OSError as exc:
                raise PublishError(
                    f"reprise impossible : la sauvegarde {paths.previous} n'a pas pu être "
                    f"restaurée ({_describe(exc)}) ; la renommer en {paths.output} pour la "
                    "récupérer",
                    recovery_path=paths.previous,
                ) from None
            actions.append(f"ancienne publication restaurée depuis {paths.previous}")
        else:
            if problems := _missing_or_invalid(paths.output):
                raise PublishError(
                    f"reprise impossible : {paths.output} et {paths.previous} existent, mais la "
                    f"publication active est incomplète ({', '.join(problems)}) ; la sauvegarde "
                    f"est conservée dans {paths.previous}",
                    recovery_path=paths.previous,
                )
            try:
                _remove(paths.previous)
            except OSError as exc:
                raise PublishError(
                    f"reprise impossible : la sauvegarde périmée {paths.previous} n'a pas pu être "
                    f"supprimée ({_describe(exc)})",
                    recovery_path=paths.previous,
                ) from None
            actions.append(f"sauvegarde périmée supprimée : {paths.previous}")
    if paths.staging.exists():
        try:
            _remove(paths.staging)
        except OSError as exc:
            raise PublishError(
                f"reprise impossible : le staging interrompu {paths.staging} n'a pas pu être "
                f"supprimé ({_describe(exc)})"
            ) from None
        actions.append(f"staging interrompu supprimé : {paths.staging}")
    return tuple(actions)


# ---------------------------------------------------------------------------
# Publication
# ---------------------------------------------------------------------------


def _write_staging(paths: PublicationPaths, documents: Mapping[str, bytes]) -> None:
    try:
        paths.staging.mkdir(parents=True)
        for name in OUTPUT_FILES:
            atomic_write_bytes(paths.staging / name, documents[name])
        problems = _missing_or_invalid(paths.staging, documents)
    except OSError as exc:
        _discard_staging(paths)
        raise PublishError(
            f"écriture du staging {paths.staging} impossible ({_describe(exc)}) ; "
            "publication précédente inchangée"
        ) from None
    if problems:
        _discard_staging(paths)
        raise PublishError(
            f"staging {paths.staging} invalide ({', '.join(problems)}) ; "
            "publication précédente inchangée"
        )


def _discard_staging(paths: PublicationPaths) -> None:
    shutil.rmtree(paths.staging, ignore_errors=True)


def publish_outputs(run_dir: Path, documents: Mapping[str, bytes]) -> PublishResult:
    """Publie ensemble les trois fichiers de `documents` (nom -> octets) dans run_dir/enriched/.

    Lève PublishError si la publication n'a pas eu lieu ; l'ancienne publication est alors
    intacte, ou conservée à l'endroit indiqué par `recovery_path`.
    """
    _check_documents(documents)
    paths = PublicationPaths.of(run_dir)
    recovery = recover_publication(run_dir)

    _write_staging(paths, documents)

    replaced = paths.output.exists()
    if replaced:
        try:
            _rename(paths.output, paths.previous)
        except OSError as exc:
            _discard_staging(paths)
            raise PublishError(
                f"l'ancienne publication {paths.output} n'a pas pu être mise de côté "
                f"({_describe(exc)}) ; elle est inchangée"
            ) from None

    try:
        _rename(paths.staging, paths.output)
    except OSError as exc:
        cause = f"la nouvelle publication n'a pas pu être mise en place ({_describe(exc)})"
        _discard_staging(paths)
        if replaced:
            raise _restore(paths, cause) from None
        raise PublishError(cause) from None

    if problems := _missing_or_invalid(paths.output, documents):
        cause = f"publication non conforme dans {paths.output} ({', '.join(problems)})"
        try:
            _rename(paths.output, paths.staging)
        except OSError as exc:
            raise PublishError(
                f"{cause} ; elle n'a pas pu être retirée ({_describe(exc)})"
                + (
                    f" ; l'ancienne publication est conservée dans {paths.previous}"
                    if replaced
                    else ""
                ),
                recovery_path=paths.previous if replaced else None,
            ) from None
        _discard_staging(paths)
        if replaced:
            raise _restore(paths, cause) from None
        raise PublishError(cause)

    warnings: list[str] = []
    if replaced:
        try:
            _remove(paths.previous)
        except OSError as exc:
            warnings.append(
                f"sauvegarde {paths.previous} non supprimée ({_describe(exc)}) ; elle sera "
                "nettoyée à la prochaine publication"
            )

    files = tuple(
        PublishedFile(name, sha256_bytes(documents[name]), len(documents[name]))
        for name in OUTPUT_FILES
    )
    return PublishResult(paths.output, files, replaced, recovery, tuple(warnings))
