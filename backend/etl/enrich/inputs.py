"""Lecture et rapprochement des entrées E5 : sorties E3 (lieux, doublons) et E4 (horaires).

data/processed/<run_id>/
├── clean/places.json         lieux nettoyés (E3)            ─┐
├── clean/duplicates.json     groupes fusionnés et ambigus   ─┼─ LUS SEULEMENT
└── hours/places_hours.json   horaires interprétés (E4)      ─┘

Règles (voir docs/adr/006) :
- un fichier absent, illisible, en JSON invalide ou de structure incorrecte est une erreur ;
  aucune valeur par défaut n'est substituée à une donnée invalide ;
- les trois fichiers doivent appartenir à la même collecte (même run_id, celui du dossier) ;
- le rapprochement se fait par place_id. E4 garantit un enregistrement par lieu E3 : un lieu sans
  horaires, des horaires sans lieu, un identifiant en double ou une catégorie divergente signalent
  des fichiers issus d'exécutions différentes. Ce sont des erreurs bloquantes, jamais des lieux
  supprimés ou des horaires inventés ;
- les groupes de duplicates.json citent les éléments OSM sous la forme « type/id » ; E3 construit
  les place_id sous la forme « osm:type/id » (etl/transform/dedup.py) : conversion faite ici ;
- toutes les incohérences trouvées sont signalées ensemble ;
- les fichiers ne sont jamais modifiés (empreintes SHA-256 vérifiées avant et après lecture).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from app.domain.opening_hours import HOURS_STATUS, ParseStatus
from etl.enrich.schema import (
    DuplicateGroup,
    EnrichInputs,
    GroupOutcome,
    InputFile,
    InputRole,
    JoinedPlace,
)
from etl.hours.service import HOURS_SUBDIR, PLACES_HOURS_FILE
from etl.transform.output import DUPLICATES_FILE, PLACES_FILE
from etl.transform.service import CLEAN_SUBDIR

SUPPORTED_FORMAT_VERSIONS = frozenset({1})
RUN_ID_PATTERN = re.compile(r"\d{8}T\d{6}Z")
OSM_REF_PATTERN = re.compile(r"(node|way|relation)/[1-9]\d*")
PLACE_ID_PATTERN = re.compile(r"osm:(node|way|relation)/[1-9]\d*")
PLACE_ID_PREFIX = "osm:"
MAX_LISTED = 10  # identifiants cités par message ; le nombre total est toujours donné

INPUT_FILES: tuple[tuple[InputRole, str, str], ...] = (
    ("clean_places", CLEAN_SUBDIR, PLACES_FILE),
    ("duplicates", CLEAN_SUBDIR, DUPLICATES_FILE),
    ("places_hours", HOURS_SUBDIR, PLACES_HOURS_FILE),
)
GROUP_LISTS: tuple[tuple[str, GroupOutcome], ...] = (
    ("merged", "merge"),
    ("ambiguous", "ambiguous"),
)
HOURS_STATUS_VALUES = frozenset(HOURS_STATUS.values())
PARSE_STATUS_VALUES = frozenset(status.value for status in ParseStatus)


class EnrichInputError(Exception):
    """Entrées E3/E4 absentes, illisibles, mal formées ou incohérentes entre elles."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        lines = "\n".join(f"- {problem}" for problem in self.problems)
        super().__init__(f"entrées E5 invalides ({len(self.problems)} problème(s)) :\n{lines}")


# ---------------------------------------------------------------------------
# Localisation des fichiers
# ---------------------------------------------------------------------------


def resolve_run(processed_dir: Path, run: str) -> str:
    """« latest » : collecte la plus récente ayant une sortie E3 ; sinon run_id vérifié."""
    if run == "latest":
        runs = sorted(
            path.parent.parent.name
            for path in processed_dir.glob(f"*/{CLEAN_SUBDIR}/{PLACES_FILE}")
            if RUN_ID_PATTERN.fullmatch(path.parent.parent.name)
        )
        if not runs:
            raise EnrichInputError(
                [
                    f"aucune sortie E3 dans {processed_dir} : "
                    "lancer d'abord `python -m etl transform`"
                ]
            )
        return runs[-1]
    if not RUN_ID_PATTERN.fullmatch(run):
        raise EnrichInputError(
            [f"identifiant de collecte invalide : {run!r} (attendu AAAAMMJJTHHMMSSZ ou latest)"]
        )
    return run


def input_paths(processed_dir: Path, run_id: str) -> dict[InputRole, Path]:
    return {role: processed_dir / run_id / sub / name for role, sub, name in INPUT_FILES}


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Lecture et structure
# ---------------------------------------------------------------------------


def _listed(values: Iterable[str]) -> str:
    ordered = sorted(values)
    shown = ", ".join(ordered[:MAX_LISTED])
    more = len(ordered) - MAX_LISTED
    return f"{len(ordered)} : {shown}" + (f" (et {more} autre(s))" if more > 0 else "")


def _read_json(path: Path, problems: list[str]) -> tuple[dict[str, Any], str] | None:
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        problems.append(f"{path} introuvable")
        return None
    except OSError as exc:
        problems.append(f"{path} illisible : {exc.strerror or exc}")
        return None
    try:
        data = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        problems.append(f"{path} : JSON invalide ({exc})")
        return None
    if not isinstance(data, dict):
        problems.append(f"{path} : la racine doit être un objet JSON")
        return None
    return data, hashlib.sha256(content).hexdigest()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _check_header(name: str, data: Mapping[str, Any], list_keys: tuple[str, ...]) -> list[str]:
    problems: list[str] = []
    if not _is_int(data.get("format_version")) or (
        data["format_version"] not in SUPPORTED_FORMAT_VERSIONS
    ):
        problems.append(
            f"{name} : format_version {data.get('format_version')!r} non pris en charge"
        )
    run_id = data.get("run_id")
    if not isinstance(run_id, str) or not RUN_ID_PATTERN.fullmatch(run_id):
        problems.append(f"{name} : run_id {run_id!r} absent ou invalide")
    for key in list_keys:
        if not isinstance(data.get(key), list):
            problems.append(f"{name} : liste « {key} » absente ou invalide")
    if "places" in list_keys and isinstance(data.get("places"), list):
        count = data.get("count")
        if not _is_int(count) or count != len(data["places"]):
            problems.append(
                f"{name} : compteur count={count!r} incohérent avec {len(data['places'])} lieux"
            )
    return problems


def _check_place_id(label: str, record: Mapping[str, Any], problems: list[str]) -> None:
    place_id = record.get("place_id")
    if not isinstance(place_id, str) or not PLACE_ID_PATTERN.fullmatch(place_id):
        problems.append(f"{label} : place_id {place_id!r} absent ou invalide")
    if not _is_text(record.get("category")):
        problems.append(f"{label} : category absente ou invalide")


def _check_clean_place(label: str, place: Any) -> list[str]:
    if not isinstance(place, dict):
        return [f"{label} : le lieu doit être un objet JSON"]
    problems: list[str] = []
    _check_place_id(label, place, problems)
    name = place.get("name")
    if not isinstance(name, dict) or not _is_text(name.get("display")):
        problems.append(f"{label} : name.display absent ou invalide")
    coordinates = place.get("coordinates")
    if not isinstance(coordinates, dict) or not all(
        _is_number(coordinates.get(axis)) for axis in ("lat", "lon")
    ):
        problems.append(f"{label} : coordinates.lat/lon absents ou non numériques")
    for key in ("attributes", "tags"):
        if not isinstance(place.get(key), dict):
            problems.append(f"{label} : « {key} » absent ou invalide (objet attendu)")
    for key in ("sources", "warnings"):
        if not isinstance(place.get(key), list):
            problems.append(f"{label} : « {key} » absent ou invalide (liste attendue)")
    return problems


def _check_hours_place(label: str, record: Any) -> list[str]:
    if not isinstance(record, dict):
        return [f"{label} : l'enregistrement doit être un objet JSON"]
    problems: list[str] = []
    _check_place_id(label, record, problems)
    hours = record.get("opening_hours")
    if not isinstance(hours, dict):
        return [*problems, f"{label} : opening_hours absent ou invalide (objet attendu)"]
    hours_status, parse_status = hours.get("hours_status"), hours.get("parse_status")
    if hours_status not in HOURS_STATUS_VALUES:
        problems.append(f"{label} : hours_status {hours_status!r} inconnu")
    if parse_status not in PARSE_STATUS_VALUES:
        problems.append(f"{label} : parse_status {parse_status!r} inconnu")
    elif hours_status in HOURS_STATUS_VALUES and HOURS_STATUS[ParseStatus(parse_status)] != (
        hours_status
    ):
        problems.append(
            f"{label} : hours_status {hours_status!r} incohérent avec parse_status {parse_status!r}"
        )
    return problems


def _check_group(label: str, group: Any, outcome: GroupOutcome) -> list[str]:
    if not isinstance(group, dict):
        return [f"{label} : le groupe doit être un objet JSON"]
    problems: list[str] = []
    if group.get("outcome") != outcome:
        problems.append(f"{label} : outcome {group.get('outcome')!r} (attendu {outcome!r})")
    members = group.get("members")
    if (
        not isinstance(members, list)
        or len(members) < 2
        or not all(isinstance(m, str) and OSM_REF_PATTERN.fullmatch(m) for m in members)
    ):
        problems.append(f"{label} : members doit lister au moins 2 références OSM « type/id »")
        members = None
    elif len(set(members)) != len(members):
        problems.append(f"{label} : membre cité deux fois")
    primary = group.get("primary")
    if outcome == "merge":
        if members is not None and primary not in members:
            problems.append(f"{label} : primary {primary!r} absent des membres")
    elif primary is not None:
        problems.append(f"{label} : primary doit être null pour un groupe ambigu")
    if not _is_text(group.get("decided_by")):
        problems.append(f"{label} : decided_by absent ou invalide")
    reasons = group.get("reasons")
    if not isinstance(reasons, list) or not all(isinstance(r, str) for r in reasons):
        problems.append(f"{label} : reasons doit être une liste de textes")
    if not isinstance(group.get("pairs"), list):
        problems.append(f"{label} : pairs absent ou invalide (liste attendue)")
    return problems


def _check_structure(role: InputRole, name: str, data: Mapping[str, Any]) -> list[str]:
    if role == "duplicates":
        problems = _check_header(name, data, tuple(key for key, _ in GROUP_LISTS))
        for key, outcome in GROUP_LISTS:
            for index, group in enumerate(data.get(key) or []):
                problems += _check_group(f"{name} : {key}[{index}]", group, outcome)
        return problems
    problems = _check_header(name, data, ("places",))
    check = _check_clean_place if role == "clean_places" else _check_hours_place
    for index, record in enumerate(data.get("places") or []):
        problems += check(f"{name} : places[{index}]", record)
    return problems


# ---------------------------------------------------------------------------
# Rapprochement
# ---------------------------------------------------------------------------


def to_place_id(ref: str) -> str:
    """Référence OSM de duplicates.json (« node/1 ») -> place_id E3 (« osm:node/1 »)."""
    return PLACE_ID_PREFIX + ref


def _build_group(record: Mapping[str, Any], outcome: GroupOutcome) -> DuplicateGroup:
    members = tuple(sorted(to_place_id(ref) for ref in record["members"]))
    primary = record["primary"]
    return DuplicateGroup(
        group_id=f"{outcome}:{'+'.join(members)}",
        outcome=outcome,
        members=members,
        primary=None if primary is None else to_place_id(primary),
        decided_by=record["decided_by"],
        reasons=tuple(record["reasons"]),
        record=record,
    )


def _duplicated(ids: Iterable[str]) -> list[str]:
    return [value for value, count in Counter(ids).items() if count > 1]


def _join(
    run_id: str,
    files: tuple[InputFile, ...],
    clean: Mapping[str, Any],
    duplicates: Mapping[str, Any],
    hours: Mapping[str, Any],
) -> EnrichInputs:
    problems: list[str] = []
    clean_records: list[dict[str, Any]] = clean["places"]
    hours_records: list[dict[str, Any]] = hours["places"]

    for name, records in ((PLACES_FILE, clean_records), (PLACES_HOURS_FILE, hours_records)):
        if repeated := _duplicated(r["place_id"] for r in records):
            problems.append(f"{name} : place_id en double, {_listed(repeated)}")
    places_by_id = {r["place_id"]: r for r in clean_records}
    hours_by_id = {r["place_id"]: r for r in hours_records}

    if missing := places_by_id.keys() - hours_by_id.keys():
        problems.append(f"lieux E3 sans horaires E4, {_listed(missing)}")
    if orphans := hours_by_id.keys() - places_by_id.keys():
        problems.append(f"horaires E4 sans lieu E3, {_listed(orphans)}")
    if diverging := [
        f"{pid} ({places_by_id[pid]['category']} / {hours_by_id[pid]['category']})"
        for pid in places_by_id.keys() & hours_by_id.keys()
        if places_by_id[pid]["category"] != hours_by_id[pid]["category"]
    ]:
        problems.append(f"catégorie différente entre E3 et E4, {_listed(diverging)}")

    groups = {
        outcome: [_build_group(record, outcome) for record in duplicates[key]]
        for key, outcome in GROUP_LISTS
    }
    for outcome, group_list in groups.items():
        if repeated := _duplicated(g.group_id for g in group_list):
            problems.append(f"{DUPLICATES_FILE} : groupe {outcome} en double, {_listed(repeated)}")

    for group in groups["ambiguous"]:
        if absent := [m for m in group.members if m not in places_by_id]:
            problems.append(
                f"groupe ambigu {group.group_id} : membres absents des lieux E3 {absent}"
            )

    merged_of: dict[str, str] = {}
    for group in groups["merge"]:
        assert group.primary is not None  # garanti par _check_group
        primary = places_by_id.get(group.primary)
        if primary is None:
            problems.append(
                f"groupe fusionné {group.group_id} : lieu retenu {group.primary} absent"
            )
            continue
        if group.primary in merged_of:
            problems.append(f"{group.primary} est le lieu retenu de plusieurs groupes fusionnés")
        merged_of[group.primary] = group.group_id
        source_refs = {
            to_place_id(source["ref"])
            for source in primary["sources"]
            if isinstance(source, dict) and isinstance(source.get("ref"), str)
        }
        for member in group.members:
            if member == group.primary:
                continue
            if member in places_by_id:
                problems.append(
                    f"groupe fusionné {group.group_id} : {member} existe encore comme lieu"
                )
            if member not in source_refs:
                problems.append(
                    f"groupe fusionné {group.group_id} : {member} absent des sources de "
                    f"{group.primary}"
                )

    if problems:
        raise EnrichInputError(problems)

    ambiguous_of: dict[str, list[str]] = {}
    for group in sorted(groups["ambiguous"], key=lambda g: g.group_id):
        for member in group.members:
            ambiguous_of.setdefault(member, []).append(group.group_id)

    places = tuple(
        JoinedPlace(
            place_id=pid,
            category=record["category"],
            place=record,
            hours=hours_by_id[pid],
            merged_group_id=merged_of.get(pid),
            ambiguous_group_ids=tuple(ambiguous_of.get(pid, ())),
        )
        for pid, record in sorted(places_by_id.items())
    )
    # Conservation : exactement les lieux de E3, ni plus ni moins.
    if len(places) != len(clean_records) or {p.place_id for p in places} != places_by_id.keys():
        raise EnrichInputError(
            [
                f"conservation non respectée : {len(clean_records)} lieux E3, "
                f"{len(places)} rapprochés"
            ]
        )
    return EnrichInputs(
        run_id=run_id,
        files=files,
        places=places,
        merged_groups=tuple(sorted(groups["merge"], key=lambda g: g.group_id)),
        ambiguous_groups=tuple(sorted(groups["ambiguous"], key=lambda g: g.group_id)),
    )


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------


def load_inputs(processed_dir: Path, run: str = "latest") -> EnrichInputs:
    """Lit, valide et rapproche les sorties E3/E4 d'une collecte. Lève EnrichInputError."""
    run_id = resolve_run(processed_dir, run)
    paths = input_paths(processed_dir, run_id)

    problems: list[str] = []
    documents: dict[InputRole, dict[str, Any]] = {}
    digests: dict[InputRole, str] = {}
    for role, path in paths.items():
        loaded = _read_json(path, problems)
        if loaded is not None:
            documents[role], digests[role] = loaded
    if problems:
        raise EnrichInputError(problems)

    for role, data in documents.items():
        problems += _check_structure(role, paths[role].name, data)
    if problems:
        raise EnrichInputError(problems)

    run_ids = {role: data["run_id"] for role, data in documents.items()}
    if any(value != run_id for value in run_ids.values()):
        found = ", ".join(f"{paths[role].name}={value}" for role, value in run_ids.items())
        raise EnrichInputError(
            [f"les entrées n'appartiennent pas à la même collecte ({run_id}) : {found}"]
        )

    files = tuple(InputFile(role, paths[role], digests[role]) for role in paths)
    inputs = _join(
        run_id,
        files,
        documents["clean_places"],
        documents["duplicates"],
        documents["places_hours"],
    )
    if changed := [f.path.name for f in files if sha256_of(f.path) != f.sha256]:
        raise EnrichInputError([f"fichiers modifiés pendant la lecture : {', '.join(changed)}"])
    return inputs
