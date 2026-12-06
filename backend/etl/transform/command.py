"""Sous-commande `python -m etl transform`.

Codes de sortie : 0 succès ; 1 collecte introuvable, incomplète ou corrompue, ou fichier
review_decisions.yaml mal formé ; 2 commande mal utilisée (argparse).
"""

from __future__ import annotations

import argparse
import sys

from etl.settings import ConfigError, EtlConfig
from etl.transform.service import TransformError, TransformResult, run_transform


def add_transform_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--run",
        metavar="RUN_ID|latest",
        default="latest",
        help="collecte à traiter (défaut : la plus récente)",
    )


def run_transform_command(config: EtlConfig, args: argparse.Namespace) -> int:
    try:
        result = run_transform(config, run=args.run)
    except ConfigError as exc:
        print("Décisions de revue invalides :", file=sys.stderr)
        for message in exc.errors:
            print(f"  - {message}", file=sys.stderr)
        return 1
    except TransformError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    print(format_transform_report(result))
    return 0


def format_transform_report(result: TransformResult) -> str:
    report = result.report
    counts = report["counts"]
    lines = [
        f"Nettoyage de la collecte {result.run_id}",
        f"  {counts['unique_elements']} éléments uniques -> {counts['candidates']} valides, "
        f"{counts['rejected']} rejetés -> {counts['places']} lieux "
        f"({counts['merged_groups']} fusions, {counts['ambiguous_groups']} cas ambigus à revoir)",
        "",
        f"  {'catégorie':<17} {'éléments':>8} {'rejetés':>8} {'lieux':>6}",
    ]
    for code, stats in report["by_category"].items():
        lines.append(
            f"  {code:<17} {stats['elements']:>8} {stats['rejected']:>8} {stats['places']:>6}"
        )
    lines += ["", "  Rejets par motif :"]
    lines += [
        f"    {reason:<17} {count:>5}"
        for reason, count in report["rejected_by_reason"].items()
        if count
    ]
    if obsolete := [d for d in report["review_decisions"] if not d["applied"]]:
        lines += ["", "  AVERTISSEMENT : décisions de revue non appliquées :"]
        lines += [f"    {d['members']} : {d['detail']}" for d in obsolete]
    status = "vérifiée" if report["conservation"]["ok"] else "ÉCHEC"
    lines += [
        "",
        f"  Conservation {status} : {report['conservation']['unique_elements']} = "
        f"{report['conservation']['rejected']} rejetés + "
        f"{report['conservation']['place_sources']} sources de lieux",
        f"  Sorties : {result.output_dir}",
    ]
    return "\n".join(lines)
