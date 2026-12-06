"""Sous-commande `python -m etl hours`.

Codes de sortie : 0 succès ; 1 sortie E3 introuvable, illisible ou incohérente ;
2 commande mal utilisée (argparse).
"""

from __future__ import annotations

import argparse
import sys

from etl.hours.service import HoursError, HoursResult, run_hours
from etl.settings import EtlConfig


def add_hours_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--run",
        metavar="RUN_ID|latest",
        default="latest",
        help="sortie E3 à traiter (défaut : la plus récente)",
    )


def run_hours_command(config: EtlConfig, args: argparse.Namespace) -> int:
    try:
        result = run_hours(config, run=args.run)
    except HoursError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    print(format_hours_report(result))
    return 0


def format_hours_report(result: HoursResult) -> str:
    report = result.report
    counts = report["counts"]
    lines = [
        f"Horaires d'ouverture de la collecte {result.run_id}",
        f"  {counts['places_in']} lieux, dont {counts['with_opening_hours_tag']} avec un tag "
        f"opening_hours ({counts['distinct_values']} valeurs distinctes)",
        "",
        "  Analyse :",
        *(f"    {status:<24} {count:>5}" for status, count in report["parse_status"].items()),
        "",
        "  Fiabilité (hours_status) :",
        *(f"    {status:<24} {count:>5}" for status, count in report["hours_status"].items()),
        "",
        "  Corrections appliquées :",
        *(
            f"    {name:<26} {entry['places']:>3} lieu(x)"
            for name, entry in report["corrections"].items()
        ),
    ]
    if report["uninterpretable"] or report["invalid_syntax"]:
        lines += ["", "  Valeurs non interprétées (osm_unparsed) :"]
        for item in report["uninterpretable"] + report["invalid_syntax"]:
            lines.append(f"    {item['place_id']} {item['raw']!r} : {item['reasons'][0]}")
    status = "vérifiée" if report["conservation"]["ok"] else "ÉCHEC"
    lines += [
        "",
        f"  Conservation {status} : {report['conservation']['places_in']} lieux en entrée, "
        f"{report['conservation']['places_out']} en sortie",
        "  Horaires de repli des catégories : NON appliqués (inconnu ne veut pas dire fermé)",
        f"  Sorties : {result.output_dir}",
    ]
    return "\n".join(lines)
