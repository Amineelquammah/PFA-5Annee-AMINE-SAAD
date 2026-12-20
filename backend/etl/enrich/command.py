"""Sous-commande `python -m etl enrich`.

Codes de sortie : 0 succès ; 1 entrées E3/E4 introuvables ou incohérentes, fichier
catalogue_decisions.yaml mal formé, échec d'une étape d'enrichissement ou de la publication ;
2 commande mal utilisée (argparse).
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter

from etl.enrich.inputs import EnrichInputError
from etl.enrich.publish import PublishError
from etl.enrich.selection import PHASES
from etl.enrich.service import EnrichError, EnrichResult, run_enrich
from etl.settings import ConfigError, EtlConfig


def add_enrich_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--run",
        metavar="RUN_ID|latest",
        default="latest",
        help="collecte à enrichir (défaut : la plus récente)",
    )


def run_enrich_command(config: EtlConfig, args: argparse.Namespace) -> int:
    try:
        result = run_enrich(config, run=args.run)
    except ConfigError as exc:
        print("Décisions de catalogue invalides :", file=sys.stderr)
        for message in exc.errors:
            print(f"  - {message}", file=sys.stderr)
        return 1
    except EnrichInputError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    except (EnrichError, PublishError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        if exc.recovery_path is not None:
            print(f"  Récupération manuelle : {exc.recovery_path}", file=sys.stderr)
        return 1
    print(format_enrich_report(result))
    return 0


def format_enrich_report(result: EnrichResult) -> str:
    selection = result.selection
    totals = selection.totals
    food = selection.food
    phases = Counter(p.phase for p in selection.selected)
    lines = [
        f"Enrichissement et sélection de la collecte {result.run_id}",
        f"  {result.enriched_count} lieux enrichis, {totals['candidates']} candidats, "
        f"{totals['selected']} lieux sélectionnés "
        f"(plafond {selection.parameters['target_total']})",
        f"  Candidats écartés : {totals['ambiguous_blocked']} bloqué(s) par ambiguïté, "
        f"{totals['removed_by_food_cap']} retiré(s) par le plafond restauration",
        "",
        f"  {'catégorie':<17} {'candidats':>9} {'retenus':>8}  objectif (min-max)  statut",
    ]
    for stats in selection.by_category:
        lines.append(
            f"  {stats.category:<17} {stats.candidates:>9} {stats.selected:>8}  "
            f"{f'{stats.target} ({stats.min}-{stats.max})':<18}  {stats.status}"
        )
    lines += [
        "",
        "  Phases : " + ", ".join(f"{phase} {phases[phase]}" for phase in PHASES),
        f"  Restauration ({', '.join(food['categories'])}) : {food['selected']} lieux, "
        f"part {food['share']:.1%} (plafond {food['cap']}, {food['max_share']:.0%})",
    ]
    if selection.alerts:
        lines.append("  Alertes : " + ", ".join(selection.alerts))
    for label, shortfalls in (
        ("Minimums impossibles", selection.impossible_quotas),
        ("Objectifs non atteints", selection.unmet_targets),
    ):
        if shortfalls:
            lines.append(f"  {label} :")
            lines += [
                f"    {s.category:<17} {s.selected}/{s.expected} ({s.reason}, "
                f"{s.candidates_available} candidat(s) disponible(s))"
                for s in shortfalls
            ]
    if not (selection.alerts or selection.impossible_quotas or selection.unmet_targets):
        lines.append("  Aucune alerte ni quota non atteint")
    warnings = (*result.recovery, *result.publication.warnings)
    if warnings:
        lines += ["", "  Avertissements :", *(f"    - {warning}" for warning in warnings)]
    lines += [
        "",
        f"  Sorties : {result.output_dir}",
        *(f"    {item.name:<24} sha256 {item.sha256}" for item in result.publication.files),
    ]
    return "\n".join(lines)
