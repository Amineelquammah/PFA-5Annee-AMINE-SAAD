"""E5.7 : construction des trois fichiers de sortie (docs/adr/006, « Sorties », décisions D1 à D8).

Ce module assemble des résultats déjà calculés par E5.1 à E5.6 ; il ne recalcule aucun score,
aucune décision ni aucune sélection. run_enrich (fin du module) enchaîne E5.1 à E5.6, construit
les trois documents, les contrôle et les publie ensemble (etl/enrich/publish.py).

places_enriched.json : un enregistrement par lieu E3, dans l'ordre des place_id.
- Champs E3 recopiés à l'identique (copie profonde), dans l'ordre d'E3 : place_id, category,
  other_categories, name, name_alternatives, coordinates, attributes, tags, tag_origins,
  tag_conflicts, sources. Un champ absent d'E3 reste absent : rien n'est ajouté pour compléter.
- Champ calculé : coordinates.precision, déduit de coordinates.coord_source (node -> exact,
  way_center et relation_center -> approx_center).
- Blocs E5 : merged_group_id (E5.1), values (E5.2 et E5.3), scores, eligibility et
  tourism_relevance (E5.4), ambiguity, decisions et excluded_by_decision (E5.5).
- warnings : {clean (E3, codes), values (E5.2), hours (E5.3)} ; les avertissements E5.5, qui ne
  concernent aucun lieu en particulier, vont dans le rapport.

catalogue.json : l'enregistrement enrichi complet de chaque lieu sélectionné, dans l'ordre des
rangs, avec selection {rank, rank_in_category, phase} repris de SelectionResult.

selection_report.json : SelectionResult.report_dict() sans modification, plus les blocs calculés
tourism_relevance, distributions et warnings.

Empreintes chaînées : catalogue.json cite le SHA-256 des octets de places_enriched.json ;
selection_report.json cite ceux des deux autres fichiers.

Déterminisme : lieux dans l'ordre des place_id (catalogue : ordre des rangs) ; clés dans un ordre
fixé par ce module, et dans l'ordre des fichiers d'entrée pour les copies E3/E4 ; comptages triés
par clé ; aucune date d'exécution. Sérialisation : etl/transform/output.to_json_bytes.
"""

from __future__ import annotations

import copy
import json
import tempfile
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from etl.enrich.decisions import (
    CATALOGUE_DECISIONS_FILE,
    CatalogueDecisions,
    DecisionResults,
    PlaceCuration,
    apply_decisions,
    catalogue_decisions_path,
    load_catalogue_decisions,
)
from etl.enrich.hours import EnrichHoursError, PlaceHours, compute_hours
from etl.enrich.inputs import load_inputs, resolve_run, sha256_of
from etl.enrich.publish import (
    CATALOGUE_FILE,
    PLACES_ENRICHED_FILE,
    SELECTION_REPORT_FILE,
    PublishError,
    PublishResult,
    publish_outputs,
    recover_publication,
)
from etl.enrich.relevance import EnrichRelevanceError, TourismRelevance, compute_relevance
from etl.enrich.schema import EnrichInputs, InputFile, JoinedPlace
from etl.enrich.scoring import (
    EnrichScoreError,
    PlaceScores,
    compute_scores,
    quantize,
    score_number,
    scoring_parameters,
)
from etl.enrich.selection import SelectionError, SelectionResult, select_catalogue
from etl.enrich.values import EnrichValueError, PlaceValues, compute_values
from etl.extract.raw_store import sha256_bytes
from etl.settings import CONFIG_FILES, ConfigError, CurationConfig, EtlConfig, load_etl_config
from etl.transform.output import to_json_bytes

OUTPUT_FORMAT_VERSION = 1
PRECISION_BY_COORD_SOURCE: Mapping[str, str] = {
    "node": "exact",
    "way_center": "approx_center",
    "relation_center": "approx_center",
}
INPUT_SHA_KEYS: Mapping[str, str] = {
    "clean_places": "clean_sha256",
    "duplicates": "duplicates_sha256",
    "places_hours": "hours_sha256",
}
E3_FIELDS = (
    "place_id",
    "category",
    "other_categories",
    "name",
    "name_alternatives",
    "coordinates",
    "attributes",
    "tags",
    "tag_origins",
    "tag_conflicts",
    "sources",
)
REPORT_KEYS = (
    "parameters",
    "totals",
    "by_category",
    "groups",
    "impossible_quotas",
    "unmet_targets",
    "alerts",
    "components",
    "exclusions",
    "rejected",
    "review_list",
    "decisions",
)
RELEVANCE_VALUES = ("primary", "secondary", "service", "not_relevant")
MISSING = "missing"  # statut D6 d'une valeur absente, utilisé comme clé de comptage


class EnrichOutputError(Exception):
    """Résultats E5 incohérents entre eux : fichiers de sortie impossibles à construire."""


# ---------------------------------------------------------------------------
# Entrées du module
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ConfigDigests:
    """Empreintes des fichiers de configuration lus par E5 ; decisions : None si le fichier
    catalogue_decisions.yaml est absent (aucune décision)."""

    categories_sha256: str
    curation_sha256: str
    decisions_sha256: str | None


def config_digests(config_dir: Path) -> ConfigDigests:
    """Empreintes de categories.yaml, curation.yaml et catalogue_decisions.yaml (lecture seule)."""

    def digest(name: str) -> str:
        return sha256_bytes((config_dir / name).read_bytes())

    decisions = config_dir / CATALOGUE_DECISIONS_FILE
    return ConfigDigests(
        categories_sha256=digest(CONFIG_FILES["categories"]),
        curation_sha256=digest(CONFIG_FILES["curation"]),
        decisions_sha256=digest(CATALOGUE_DECISIONS_FILE) if decisions.is_file() else None,
    )


@dataclass(frozen=True)
class EnrichComputation:
    """Résultats E5.1 à E5.6 d'une collecte, un élément par lieu dans l'ordre des place_id."""

    inputs: EnrichInputs
    values: tuple[PlaceValues, ...]
    hours: tuple[PlaceHours, ...]
    scores: tuple[PlaceScores, ...]
    relevance: tuple[TourismRelevance, ...]
    decisions: DecisionResults
    selection: SelectionResult
    curation: CurationConfig
    config: ConfigDigests

    def __post_init__(self) -> None:
        expected = self.inputs.place_ids()
        for label, items in (
            ("values", self.values),
            ("hours", self.hours),
            ("scores", self.scores),
            ("relevance", self.relevance),
            ("decisions", self.decisions.places),
        ):
            if tuple(item.place_id for item in items) != expected:
                raise EnrichOutputError(
                    f"{label} : les lieux ne correspondent pas aux entrées (ordre des place_id)"
                )
        if self.selection.run_id != self.inputs.run_id:
            raise EnrichOutputError(
                f"sélection de la collecte {self.selection.run_id}, entrées de {self.inputs.run_id}"
            )
        if unknown := set(self.selection.selected_ids()) - set(expected):
            raise EnrichOutputError(f"lieux sélectionnés absents des entrées : {sorted(unknown)}")

    def rows(
        self,
    ) -> Iterable[
        tuple[JoinedPlace, PlaceValues, PlaceHours, PlaceScores, TourismRelevance, PlaceCuration]
    ]:
        return zip(
            self.inputs.places,
            self.values,
            self.hours,
            self.scores,
            self.relevance,
            self.decisions.places,
            strict=True,
        )


# ---------------------------------------------------------------------------
# Enregistrement enrichi d'un lieu
# ---------------------------------------------------------------------------


def coordinates_precision(coord_source: Any) -> str:
    """Précision des coordonnées (champ calculé, décision D2)."""
    if coord_source not in PRECISION_BY_COORD_SOURCE:
        raise EnrichOutputError(f"coord_source inconnu ou absent : {coord_source!r}")
    return PRECISION_BY_COORD_SOURCE[coord_source]


def enriched_record(
    place: JoinedPlace,
    values: PlaceValues,
    hours: PlaceHours,
    scores: PlaceScores,
    relevance: TourismRelevance,
    curation: PlaceCuration,
) -> dict[str, Any]:
    """Enregistrement de places_enriched.json (voir l'en-tête du module)."""
    ids = {values.place_id, hours.place_id, scores.place_id, relevance.place_id, curation.place_id}
    if ids != {place.place_id}:
        raise EnrichOutputError(f"{place.place_id} : résultats E5 d'autres lieux ({sorted(ids)})")
    record: dict[str, Any] = {}
    for key in E3_FIELDS:
        if key in place.place:
            record[key] = copy.deepcopy(place.place[key])
    coordinates = record["coordinates"]
    try:
        coordinates["precision"] = coordinates_precision(coordinates.get("coord_source"))
    except EnrichOutputError as exc:
        raise EnrichOutputError(f"{place.place_id} : {exc}") from None

    curation_dict = curation.to_dict()
    record.update(
        {
            "merged_group_id": place.merged_group_id,
            "values": {
                "cost_mad": values.cost_mad.to_dict(),
                "visit_duration_min": values.visit_duration_min.to_dict(),
                "opening_hours": hours.opening_hours.to_dict(),
                "assumed_opening_hours": hours.assumed_opening_hours.to_dict(),
            },
            "scores": scores.scores_dict(),
            "eligibility": scores.eligibility.to_dict(),
            "tourism_relevance": relevance.to_dict(),
            "ambiguity": curation_dict["ambiguity"],
            "decisions": curation_dict["decisions"],
            "excluded_by_decision": curation_dict["excluded_by_decision"],
            "warnings": {
                "clean": copy.deepcopy(list(place.place["warnings"])),
                "values": [w.to_dict() for w in values.warnings],
                "hours": [w.to_dict() for w in hours.warnings],
            },
        }
    )
    return record


def enriched_records(computation: EnrichComputation) -> tuple[dict[str, Any], ...]:
    return tuple(enriched_record(*row) for row in computation.rows())


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


def places_enriched_document(
    computation: EnrichComputation, records: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    config = computation.config
    digests = {f.role: f.sha256 for f in computation.inputs.files}
    return {
        "format_version": OUTPUT_FORMAT_VERSION,
        "run_id": computation.inputs.run_id,
        "inputs": {
            **{INPUT_SHA_KEYS[role]: digests[role] for role in INPUT_SHA_KEYS},
            "categories_sha256": config.categories_sha256,
            "curation_sha256": config.curation_sha256,
            "decisions_sha256": config.decisions_sha256,
        },
        "scoring": scoring_parameters(computation.curation),
        "count": len(records),
        "places": list(records),
    }


def catalogue_document(
    computation: EnrichComputation, records: Sequence[Mapping[str, Any]], enriched_sha256: str
) -> dict[str, Any]:
    """Lieux sélectionnés, dans l'ordre des rangs, avec leur bloc selection (décision D8)."""
    by_id = {record["place_id"]: record for record in records}
    places = []
    for selected in computation.selection.selected:
        record = copy.deepcopy(dict(by_id[selected.place_id]))
        record["selection"] = {
            "rank": selected.rank,
            "rank_in_category": selected.rank_in_category,
            "phase": selected.phase,
        }
        places.append(record)
    return {
        "format_version": OUTPUT_FORMAT_VERSION,
        "run_id": computation.inputs.run_id,
        "inputs": {
            "enriched_sha256": enriched_sha256,
            "curation_sha256": computation.config.curation_sha256,
            "decisions_sha256": computation.config.decisions_sha256,
        },
        "count": len(places),
        "places": places,
    }


def median(values: Sequence[Decimal]) -> Decimal:
    """Médiane ; nombre pair de valeurs : moyenne des deux valeurs centrales, arrondie comme
    les scores (6 décimales, ROUND_HALF_UP)."""
    if not values:
        raise ValueError("médiane d'un ensemble vide")
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return quantize((ordered[middle - 1] + ordered[middle]) / 2)


def numeric_summary(values: Sequence[Decimal]) -> dict[str, Any]:
    """{count, min, max, median} ; min, max et median valent null pour un ensemble vide."""
    if not values:
        return {"count": 0, "min": None, "max": None, "median": None}
    return {
        "count": len(values),
        "min": score_number(min(values)),
        "max": score_number(max(values)),
        "median": score_number(median(values)),
    }


def count_by(values: Iterable[str]) -> dict[str, int]:
    """Comptage par valeur, clés triées."""
    return dict(sorted(Counter(values).items()))


def _distributions_of(computation: EnrichComputation, ids: frozenset[str] | None) -> dict[str, Any]:
    rows = [row for row in computation.rows() if ids is None or row[0].place_id in ids]
    return {
        "quality": numeric_summary([scores.quality for _, _, _, scores, _, _ in rows]),
        "rank_score": numeric_summary([scores.rank_score for _, _, _, scores, _, _ in rows]),
        "osm_notoriety_proxy": numeric_summary(
            [scores.osm_notoriety_proxy.score for _, _, _, scores, _, _ in rows]
        ),
        "hours_status": count_by(
            place.hours["opening_hours"]["hours_status"] for place, *_ in rows
        ),
        "cost_origin": count_by(values.cost_mad.origin or MISSING for _, values, *_ in rows),
        "duration_origin": count_by(
            values.visit_duration_min.origin or MISSING for _, values, *_ in rows
        ),
    }


def distributions(computation: EnrichComputation) -> dict[str, Any]:
    """Distributions (décision D5) sur tous les lieux et sur les lieux sélectionnés.
    cost_origin et duration_origin : origine D6, ou « missing » pour une valeur absente."""
    return {
        "all": _distributions_of(computation, None),
        "selected": _distributions_of(computation, frozenset(computation.selection.selected_ids())),
    }


def _codes(warnings: Iterable[Any], label: str) -> Iterable[str]:
    for warning in warnings:
        if not isinstance(warning, str):
            raise EnrichOutputError(f"avertissement {label} mal formé : {warning!r}")
        yield warning


def warnings_summary(computation: EnrichComputation) -> dict[str, Any]:
    """Avertissements par code (décision D6) : par lieu (E3, E5.2, E5.3) et globaux (E5.5)."""
    clean: Counter[str] = Counter()
    values: Counter[str] = Counter()
    hours: Counter[str] = Counter()
    for place, place_values, place_hours, *_ in computation.rows():
        clean.update(_codes(place.place["warnings"], f"E3 de {place.place_id}"))
        values.update(w.code for w in place_values.warnings)
        hours.update(w.code for w in place_hours.warnings)
    global_warnings = computation.decisions.warnings
    return {
        "places": {
            "clean": dict(sorted(clean.items())),
            "values": dict(sorted(values.items())),
            "hours": dict(sorted(hours.items())),
        },
        "global": {
            "decisions": {
                "by_code": count_by(w.code for w in global_warnings),
                "items": [w.to_dict() for w in global_warnings],
            }
        },
    }


def relevance_counts(computation: EnrichComputation) -> dict[str, int]:
    """tourism_relevance sur tous les lieux ; les 4 valeurs sont toujours présentes."""
    counts = Counter(r.value for r in computation.relevance)
    if unknown := set(counts) - set(RELEVANCE_VALUES):
        raise EnrichOutputError(f"valeurs de tourism_relevance inconnues : {sorted(unknown)}")
    return {value: counts[value] for value in RELEVANCE_VALUES}


def selection_report_document(
    computation: EnrichComputation, enriched_sha256: str, catalogue_sha256: str
) -> dict[str, Any]:
    report = computation.selection.report_dict()
    if set(report) != {"run_id", *REPORT_KEYS}:
        raise EnrichOutputError(f"rapport E5.6 inattendu : clés {sorted(report)}")
    document: dict[str, Any] = {
        "format_version": OUTPUT_FORMAT_VERSION,
        "run_id": computation.inputs.run_id,
        "inputs": {
            "enriched_sha256": enriched_sha256,
            "catalogue_sha256": catalogue_sha256,
            "curation_sha256": computation.config.curation_sha256,
            "decisions_sha256": computation.config.decisions_sha256,
        },
    }
    for key in REPORT_KEYS:
        document[key] = report[key]
        if key == "groups":
            document["tourism_relevance"] = relevance_counts(computation)
    document["distributions"] = distributions(computation)
    document["warnings"] = warnings_summary(computation)
    return document


# ---------------------------------------------------------------------------
# Sérialisation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EnrichDocuments:
    """Les trois fichiers sérialisés (octets exacts à publier)."""

    places_enriched: bytes
    catalogue: bytes
    selection_report: bytes

    @property
    def places_enriched_sha256(self) -> str:
        return sha256_bytes(self.places_enriched)

    @property
    def catalogue_sha256(self) -> str:
        return sha256_bytes(self.catalogue)

    @property
    def selection_report_sha256(self) -> str:
        return sha256_bytes(self.selection_report)

    def files(self) -> dict[str, bytes]:
        """Nom de fichier -> octets, pour publish_outputs."""
        return {
            PLACES_ENRICHED_FILE: self.places_enriched,
            CATALOGUE_FILE: self.catalogue,
            SELECTION_REPORT_FILE: self.selection_report,
        }


def build_documents(computation: EnrichComputation) -> EnrichDocuments:
    """Construit et sérialise les trois fichiers, dans l'ordre imposé par les empreintes."""
    records = enriched_records(computation)
    enriched = to_json_bytes(places_enriched_document(computation, records))
    catalogue = to_json_bytes(catalogue_document(computation, records, sha256_bytes(enriched)))
    report = to_json_bytes(
        selection_report_document(computation, sha256_bytes(enriched), sha256_bytes(catalogue))
    )
    return EnrichDocuments(enriched, catalogue, report)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


class EnrichError(Exception):
    """Échec d'une étape d'E5.7 : `step` nomme l'étape ; l'erreur d'origine est conservée dans
    __cause__. `recovery_path` : dossier à récupérer à la main après un échec de publication.

    Les erreurs d'entrée (EnrichInputError) et de configuration des décisions (ConfigError) ne
    sont pas enveloppées : elles portent déjà la liste de leurs problèmes."""

    def __init__(self, step: str, message: str, recovery_path: Path | None = None) -> None:
        super().__init__(f"{step} : {message}")
        self.step = step
        self.recovery_path = recovery_path


@dataclass(frozen=True)
class EnrichResult:
    run_id: str
    output_dir: Path
    inputs: tuple[InputFile, ...]  # fichiers E3/E4 lus, avec leur SHA-256
    config: ConfigDigests
    selection: SelectionResult
    enriched_count: int
    publication: PublishResult  # fichiers publiés (SHA-256, tailles), reprise, avertissements
    recovery: tuple[str, ...]  # actions de reprise effectuées avant le traitement


COMPUTATION_ERRORS: tuple[type[Exception], ...] = (
    EnrichValueError,
    EnrichHoursError,
    EnrichScoreError,
    EnrichRelevanceError,
    SelectionError,
    EnrichOutputError,
)


def _step(label: str, function: Any, *args: Any) -> Any:
    """Appelle une étape métier ; ses erreurs connues deviennent EnrichError(label), avec l'erreur
    d'origine en __cause__."""
    try:
        return function(*args)
    except COMPUTATION_ERRORS as exc:
        raise EnrichError(label, str(exc)) from exc


def verify_documents(computation: EnrichComputation, documents: EnrichDocuments) -> None:
    """Contrôles avant publication : identifiants, sélection, comptes et empreintes chaînées."""
    enriched = json.loads(documents.places_enriched)
    catalogue = json.loads(documents.catalogue)
    report = json.loads(documents.selection_report)
    selection = computation.selection
    problems = []
    if tuple(p["place_id"] for p in enriched["places"]) != computation.inputs.place_ids():
        problems.append("places_enriched.json ne contient pas exactement les lieux des entrées")
    if tuple(p["place_id"] for p in catalogue["places"]) != selection.selected_ids():
        problems.append("catalogue.json ne contient pas exactement selected_ids()")
    expected_selection = [
        {"rank": s.rank, "rank_in_category": s.rank_in_category, "phase": s.phase}
        for s in selection.selected
    ]
    if [p["selection"] for p in catalogue["places"]] != expected_selection:
        problems.append("rangs ou phases du catalogue différents de SelectionResult")
    counts = {
        "places_enriched.count": enriched["count"],
        "entrées": len(computation.inputs.places),
        "totals.input": report["totals"]["input"],
    }
    if len(set(counts.values())) != 1 or enriched["count"] != len(enriched["places"]):
        problems.append(f"nombres de lieux incohérents : {counts}")
    selected = {
        "catalogue.count": catalogue["count"],
        "catalogue.places": len(catalogue["places"]),
        "totals.selected": report["totals"]["selected"],
        "selected": len(selection.selected),
    }
    if len(set(selected.values())) != 1:
        problems.append(f"nombres de lieux sélectionnés incohérents : {selected}")
    if catalogue["inputs"]["enriched_sha256"] != documents.places_enriched_sha256 or report[
        "inputs"
    ]["enriched_sha256"] != (documents.places_enriched_sha256):
        problems.append("empreinte de places_enriched.json incorrecte dans les autres fichiers")
    if report["inputs"]["catalogue_sha256"] != documents.catalogue_sha256:
        problems.append("empreinte de catalogue.json incorrecte dans selection_report.json")
    run_ids = {enriched["run_id"], catalogue["run_id"], report["run_id"]}
    if run_ids != {computation.inputs.run_id}:
        problems.append(f"run_id incohérents : {sorted(run_ids)}")
    if problems:
        raise EnrichError("contrôle des documents", " ; ".join(problems))


def _check_unchanged(inputs: EnrichInputs, config_dir: Path, digests: ConfigDigests) -> None:
    """Refuse la publication si une entrée E3/E4 ou un fichier de configuration a changé."""
    changed = []
    for item in inputs.files:
        try:
            current = sha256_of(item.path)
        except OSError:
            current = None
        if current != item.sha256:
            changed.append(str(item.path))
    try:
        current_config = config_digests(config_dir)
    except OSError:
        current_config = None
    if current_config != digests:
        changed.append(f"configuration ({config_dir})")
    if changed:
        raise EnrichError(
            "vérification des entrées",
            "fichiers modifiés pendant le traitement, publication refusée : " + ", ".join(changed),
        )


@dataclass(frozen=True)
class ConfigSnapshot:
    """Octets des fichiers de configuration, lus une seule fois au début de run_enrich.

    Les empreintes enregistrées sont celles de CES octets, et verify_config prouve que la
    configuration utilisée par les calculs est exactement celle qu'ils décrivent.
    `decisions` : None si catalogue_decisions.yaml est absent."""

    files: Mapping[str, bytes]  # CONFIG_FILES (pipeline, categories, curation), par nom
    decisions: bytes | None

    def digests(self) -> ConfigDigests:
        return ConfigDigests(
            categories_sha256=sha256_bytes(self.files[CONFIG_FILES["categories"]]),
            curation_sha256=sha256_bytes(self.files[CONFIG_FILES["curation"]]),
            decisions_sha256=None if self.decisions is None else sha256_bytes(self.decisions),
        )


def snapshot_config(config_dir: Path) -> ConfigSnapshot:
    """Lit une fois les fichiers de configuration. OSError si l'un d'eux est illisible."""
    decisions = catalogue_decisions_path(config_dir)
    return ConfigSnapshot(
        files={name: (config_dir / name).read_bytes() for name in CONFIG_FILES.values()},
        decisions=decisions.read_bytes() if decisions.is_file() else None,
    )


def verify_config(config: EtlConfig, snapshot: ConfigSnapshot) -> CatalogueDecisions:
    """Recharge la configuration depuis les octets de `snapshot`, avec les chargeurs du projet
    (load_etl_config, load_catalogue_decisions) appliqués à une copie privée de ces octets.

    - categories.yaml et curation.yaml : les modèles obtenus doivent être égaux à ceux de
      `config`, chargés plus tôt par l'appelant ; sinon le fichier a changé entre-temps.
    - catalogue_decisions.yaml : les décisions renvoyées sont celles des octets de `snapshot` ;
      ce sont elles qu'utilise E5.5 (ConfigError si le fichier est mal formé).

    Ainsi les empreintes de `snapshot` désignent exactement la configuration des calculs ; un
    changement sans effet sur les modèles (commentaire, mise en forme) actualise l'empreinte."""
    with tempfile.TemporaryDirectory(prefix="etl-enrich-config-") as directory:
        copy_dir = Path(directory)
        for name, data in snapshot.files.items():
            (copy_dir / name).write_bytes(data)
        decisions_path = catalogue_decisions_path(copy_dir)
        if snapshot.decisions is not None:
            decisions_path.write_bytes(snapshot.decisions)
        try:
            reloaded = load_etl_config(copy_dir)
        except ConfigError as exc:
            raise EnrichError(
                "configuration",
                "fichiers modifiés depuis leur chargement et désormais invalides : "
                + " ; ".join(exc.errors),
            ) from exc
        decisions = load_catalogue_decisions(decisions_path)
    changed = [
        CONFIG_FILES[key]
        for key in ("categories", "curation")
        if getattr(reloaded, key) != getattr(config, key)
    ]
    if changed:
        raise EnrichError(
            "configuration",
            f"{', '.join(changed)} modifié(s) depuis le chargement de la configuration "
            f"({config.config_dir}) : relancer la commande",
        )
    return decisions


def run_enrich(
    config: EtlConfig, *, run: str = "latest", processed_dir: Path | None = None
) -> EnrichResult:
    """E5.7 : enrichit une collecte, sélectionne le catalogue et publie les trois fichiers.

    Lève EnrichInputError (entrées E3/E4), ConfigError (catalogue_decisions.yaml) ou EnrichError
    (étape nommée) ; en cas d'erreur, aucune nouvelle publication n'est installée.
    """
    processed_dir = processed_dir or config.processed_dir
    run_id = resolve_run(processed_dir, run)
    run_dir = processed_dir / run_id

    try:
        recovery = recover_publication(run_dir)
    except PublishError as exc:
        raise EnrichError("reprise", str(exc), exc.recovery_path) from exc

    try:
        snapshot = snapshot_config(config.config_dir)
    except OSError as exc:
        raise EnrichError("configuration", f"lecture impossible ({exc})") from exc
    decisions_file = verify_config(config, snapshot)
    digests = snapshot.digests()

    inputs = load_inputs(processed_dir, run_id)

    values = _step("E5.2 coût et durée", compute_values, inputs, config.categories)
    hours = _step("E5.3 horaires", compute_hours, inputs, config.categories)
    scores = _step("E5.4 scores", compute_scores, inputs, config.curation)
    relevance = _step("E5.4 pertinence", compute_relevance, inputs)
    decisions = _step("E5.5 décisions", apply_decisions, inputs, decisions_file)
    selection = _step(
        "E5.6 sélection",
        select_catalogue,
        inputs,
        scores,
        relevance,
        decisions,
        config.curation,
    )

    computation = _step(
        "assemblage",
        EnrichComputation,
        inputs,
        values,
        hours,
        scores,
        relevance,
        decisions,
        selection,
        config.curation,
        digests,
    )
    documents = _step("construction des documents", build_documents, computation)
    verify_documents(computation, documents)
    _check_unchanged(inputs, config.config_dir, digests)

    try:
        publication = publish_outputs(run_dir, documents.files())
    except PublishError as exc:
        raise EnrichError("publication", str(exc), exc.recovery_path) from exc

    return EnrichResult(
        run_id=run_id,
        output_dir=publication.directory,
        inputs=inputs.files,
        config=digests,
        selection=selection,
        enriched_count=len(inputs.places),
        publication=publication,
        recovery=recovery + publication.recovery,
    )
