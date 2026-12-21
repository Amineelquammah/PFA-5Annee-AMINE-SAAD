"""Interface en ligne de commande du pipeline : python -m etl <commande>.

Chaque étape du pipeline ajoute sa sous-commande (extract, transform, hours, enrich, load).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from etl.enrich.command import add_enrich_arguments, run_enrich_command
from etl.extract.command import add_extract_arguments, run_extract
from etl.hours.command import add_hours_arguments, run_hours_command
from etl.settings import CONFIG_DIR_ENV, ConfigError, EtlConfig, load_etl_config
from etl.transform.command import add_transform_arguments, run_transform_command

ESTIMATE_LABEL = "(estimé)"
ASSUMPTION_LABEL = "(hypothèse)"


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        metavar="DOSSIER",
        help=f"dossier des fichiers YAML (défaut : etl/config, ou variable {CONFIG_DIR_ENV})",
    )

    parser = argparse.ArgumentParser(
        prog="python -m etl",
        description="Pipeline de données touristiques de Marrakech "
        "(OpenStreetMap -> PostgreSQL/PostGIS).",
    )
    commands = parser.add_subparsers(
        dest="command", required=True, metavar="COMMANDE", title="commandes"
    )

    config_cmd = commands.add_parser(
        "config",
        parents=[common],
        help="valider la configuration et afficher un résumé",
        description="Valide pipeline.yaml, categories.yaml et curation.yaml, "
        "puis affiche un résumé.",
    )
    config_cmd.set_defaults(handler=run_config)

    extract_cmd = commands.add_parser(
        "extract",
        parents=[common],
        help="collecter les lieux depuis Overpass API (données brutes)",
        description="Collecte une requête par catégorie et sauvegarde chaque réponse brute "
        "dans data/raw/<identifiant>/ (reprise possible avec --resume).",
    )
    add_extract_arguments(extract_cmd)
    extract_cmd.set_defaults(handler=run_extract)

    transform_cmd = commands.add_parser(
        "transform",
        parents=[common],
        help="nettoyer, normaliser et dédoublonner une collecte (données traitées)",
        description="Lit une collecte brute (lecture seule) et écrit les lieux nettoyés, "
        "les rejets, les doublons et un rapport dans data/processed/<identifiant>/clean/.",
    )
    add_transform_arguments(transform_cmd)
    transform_cmd.set_defaults(handler=run_transform_command)

    hours_cmd = commands.add_parser(
        "hours",
        parents=[common],
        help="interpréter les horaires d'ouverture des lieux nettoyés",
        description="Lit les lieux nettoyés (E3, lecture seule) et écrit les horaires "
        "interprétés et un rapport dans data/processed/<identifiant>/hours/.",
    )
    add_hours_arguments(hours_cmd)
    hours_cmd.set_defaults(handler=run_hours_command)

    enrich_cmd = commands.add_parser(
        "enrich",
        parents=[common],
        help="enrichir les lieux, sélectionner et publier le catalogue final",
        description="Lit les lieux nettoyés (E3) et leurs horaires (E4), en lecture seule, "
        "calcule valeurs, scores et sélection, puis publie ensemble places_enriched.json, "
        "catalogue.json et selection_report.json dans data/processed/<identifiant>/enriched/.",
    )
    add_enrich_arguments(enrich_cmd)
    enrich_cmd.set_defaults(handler=run_enrich_command)

    load_cmd = commands.add_parser(
        "load",
        parents=[common],
        help="charger le catalogue publié dans PostgreSQL/PostGIS",
        description="Lit et contrôle la publication E5.7 de data/processed/<identifiant>/"
        "enriched/ (lecture seule), puis la charge en une seule transaction dans la base "
        "DATABASE_URL : lieux par place_id (identifiants conservés), catégories, désactivation "
        "des lieux retirés. Un catalogue déjà chargé n'est pas rechargé.",
    )
    load_cmd.add_argument(
        "--run",
        metavar="RUN_ID|latest",
        default="latest",
        help="collecte à charger (défaut : la plus récente publication complète)",
    )
    load_cmd.set_defaults(handler=run_load_handler)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_etl_config(args.config_dir)
    except ConfigError as exc:
        print("Configuration invalide :", file=sys.stderr)
        for message in exc.errors:
            print(f"  - {message}", file=sys.stderr)
        return 1
    return args.handler(config, args)


def run_load_handler(config: EtlConfig, args: argparse.Namespace) -> int:
    """Import différé (docs/adr/007, E4-5) : seule la commande load dépend de la base ; les
    autres commandes n'importent ni SQLAlchemy ni app.core.database."""
    from etl.load.command import run_load_command

    return run_load_command(config, args)


def run_config(config: EtlConfig, args: argparse.Namespace) -> int:
    print(format_summary(config))
    return 0


def format_summary(config: EtlConfig) -> str:
    pipeline = config.pipeline
    bbox = pipeline.area.bbox
    overpass = pipeline.overpass
    dedup = pipeline.dedup
    curation = config.curation
    targets = curation.diversity.per_category

    dedup_rule = (
        f"distance <= {dedup.max_distance_m:g} m ET similarité des noms >= "
        f"{dedup.min_name_similarity:g}"
    )
    if dedup.require_same_category:
        dedup_rule += " ET même catégorie"

    lines = [
        f"Configuration valide ({config.config_dir})",
        "",
        f"Zone       : {pipeline.area.name} "
        f"(sud {bbox.south}, ouest {bbox.west}, nord {bbox.north}, est {bbox.east})",
        f"Overpass   : {len(overpass.endpoints)} serveur(s), délai {overpass.query_timeout_s} s, "
        f"{overpass.max_retries} nouvelles tentatives max, "
        f"pause {overpass.pause_between_queries_s:g} s entre requêtes",
        *(f"             - {url}" for url in overpass.endpoints),
        "Collecte   : une requête par catégorie, reprise après interruption : "
        + ("oui" if pipeline.collection.resumable else "non"),
        f"Doublons   : fusion seulement si {dedup_rule}",
        f"Données    : {config.raw_dir} (brutes), {config.processed_dir} (traitées)",
        "",
        f"Catégories ({len(config.categories.categories)}), par priorité :",
        f"  {'prio':>4}  {'code':<17} {'libellé':<27} {'durée':<16} {'coût':<17} "
        f"{'horaires de repli':<31} {'règles':>6}  objectif (min-max)",
    ]
    for category in config.categories.by_priority():
        defaults = category.estimated_defaults
        target = targets[category.code]
        duration = f"{defaults.visit_duration_min} min {ESTIMATE_LABEL}"
        cost = f"{defaults.cost_mad} MAD {ESTIMATE_LABEL}"
        hours = f"{category.fallback_opening_hours.value} {ASSUMPTION_LABEL}"
        lines.append(
            f"  {category.priority:>4}  {category.code:<17} {category.name_fr:<27} "
            f"{duration:<16} {cost:<17} {hours:<31} {len(category.osm_rules):>6}  "
            f"{target.target} ({target.min}-{target.max})"
        )

    lines += [
        "",
        f"  {ESTIMATE_LABEL}    valeur par défaut ESTIMÉE, utilisée uniquement si la donnée réelle "
        "manque ; jamais présentée comme vérifiée.",
        f"  {ASSUMPTION_LABEL} horaires SUPPOSÉS, appliqués uniquement si les horaires réels sont "
        "inconnus,",
        "               comme contrainte souple avec avertissement. "
        "Un horaire inconnu n'est jamais traité comme « fermé ».",
        "",
        f"Sélection  : jusqu'à {curation.catalogue.target_total} lieux "
        "(target_total : plafond effectif, jamais forcé à la hausse)",
        f"             alerte sous {curation.catalogue.min_total} lieux (min_total) ; "
        f"max_total {curation.catalogue.max_total} = borne de validation de target_total",
        f"             qualité minimale {curation.min_quality:g} (seuil strict) ; "
        f"restauration ({', '.join(curation.diversity.group_caps.food.categories)}) "
        f"plafonnée à {curation.food_cap} lieux "
        f"({curation.diversity.group_caps.food.max_share:.0%})",
        f"             classement = {curation.ranking.quality:g} x qualité + "
        f"{curation.ranking.osm_notoriety_proxy:g} x osm_notoriety_proxy ; "
        f"part max par catégorie {curation.diversity.max_share_per_category:.0%}",
        "             osm_notoriety_proxy : indice indirect de notoriété issu d'OpenStreetMap "
        "(pas une popularité réelle).",
        "             objectifs par catégorie indicatifs : la qualité et la diversité priment.",
    ]
    return "\n".join(lines)
