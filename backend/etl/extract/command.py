"""Sous-commande `python -m etl extract`.

Codes de sortie : 0 collecte complète ; 1 erreur (configuration, collecte à reprendre introuvable) ;
3 collecte incomplète (relancer avec --resume) ; 130 collecte interrompue (Ctrl+C).
"""

from __future__ import annotations

import argparse
import logging
import sys

from etl.extract.elements import load_run_elements
from etl.extract.overpass_client import open_overpass_client
from etl.extract.raw_store import BatchStatus, RawStoreError
from etl.extract.service import ExtractionReport, run_extraction
from etl.settings import EtlConfig

EXIT_INCOMPLETE = 3
EXIT_INTERRUPTED = 130


def add_extract_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--resume",
        metavar="RUN_ID|latest",
        default=None,
        help="reprendre une collecte existante (identifiant ou 'latest') : seuls les lots "
        "absents, en échec, corrompus ou dont la requête a changé sont collectés",
    )


def run_extract(config: EtlConfig, args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.WARNING, format="  %(levelname)s %(message)s")
    try:
        with open_overpass_client(config.pipeline.overpass) as client:
            report = run_extraction(config, client, resume=args.resume, log=print)
    except RawStoreError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    print()
    print(format_report(report))
    if report.interrupted:
        return EXIT_INTERRUPTED
    return 0 if report.complete else EXIT_INCOMPLETE


def format_report(report: ExtractionReport) -> str:
    run = report.run
    batches = run.batches()
    done = [b for b in batches if b.status is BatchStatus.DONE]
    resume_hint = f"python -m etl extract --resume {run.run_id}"

    lines = [f"Collecte {run.run_id} : {len(done)}/{len(batches)} lots terminés"]
    for batch in batches:
        if batch.status is BatchStatus.DONE:
            host = (batch.endpoint or "").split("/")[2] if batch.endpoint else "?"
            lines.append(f"  {batch.category:<17} {batch.element_count:>6} éléments   {host}")
        else:
            status = batch.status.value.upper()
            lines.append(f"  {batch.category:<17} {status:>6}   {batch.error or ''}")

    if done:
        summary = load_run_elements(run)
        timestamps = sorted({b.osm_base_timestamp for b in done if b.osm_base_timestamp})
        lines += [
            f"  Total : {summary.total_raw} éléments lus, {len(summary.elements)} uniques "
            f"({summary.in_several_batches} présents dans plusieurs lots), "
            f"{summary.without_coordinates} sans coordonnées",
            f"  Données OSM du : {', '.join(timestamps)}",
            f"  Dossier : {run.directory}",
        ]

    if report.interrupted:
        lines += ["", f"Collecte INTERROMPUE. Pour reprendre : {resume_hint}"]
    elif not report.complete:
        lines += ["", f"Collecte INCOMPLÈTE. Pour reprendre : {resume_hint}"]
    return "\n".join(lines)
