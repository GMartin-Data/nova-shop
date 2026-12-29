"""Journal lines of a dbt run: python -m etl.dbt_journal, right after dbt build.

dbt describes each run in target/run_results.json; this module turns it into lines of
etl_log.csv, one per table fed (snapshots, dimensions, facts). Views store nothing: no line.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from etl.journal import JournalLine, Statut, append_journal

logger = logging.getLogger(__name__)

# Table fed -> table it reads, staging views looked through. A table missing here stops the
# journal (KeyError): a new model must say what it reads.
SOURCES = {
    "snapshot.nova_shop.snap_clients": "source.nova_shop.oltp_src.clients",
    "snapshot.nova_shop.snap_produits": "source.nova_shop.oltp_src.produits",
    "model.nova_shop.dim_client": "snapshot.nova_shop.snap_clients",
    "model.nova_shop.dim_produit": "snapshot.nova_shop.snap_produits",
    "model.nova_shop.dim_categorie": "source.nova_shop.oltp_src.categories",
    "model.nova_shop.dim_date": "source.nova_shop.oltp_src.ventes",
    "model.nova_shop.fct_ventes": "source.nova_shop.oltp_src.ventes",
}


def _relation(manifest: dict[str, Any], unique_id: str) -> tuple[str, str]:
    """Return the (schema, table) of a source or node: the schema depends on the dbt target."""
    if unique_id in manifest["sources"]:
        source = manifest["sources"][unique_id]
        return source["schema"], source["identifier"]
    node = manifest["nodes"][unique_id]
    return node["schema"], node["alias"]


def _failed_tests(results: list[dict[str, Any]], manifest: dict[str, Any]) -> dict[str, list[str]]:
    """Return table -> names of its failed tests."""
    failed: dict[str, list[str]] = {}
    for result in results:
        node = manifest["nodes"][result["unique_id"]]
        if node["resource_type"] == "test" and result["status"] in ("fail", "error"):
            # A generic test belongs to one table; a singular one to every table it reads.
            attached = node.get("attached_node")
            for table in [attached] if attached else node["depends_on"]["nodes"]:
                failed.setdefault(table, []).append(node["name"])
    return failed


def _local_times(result: dict[str, Any], now: datetime) -> tuple[datetime, datetime]:
    """Return the start and end of a node in local time; dbt writes UTC, nothing if skipped."""
    if not result["timing"]:
        return now, now
    starts = [datetime.fromisoformat(step["started_at"]) for step in result["timing"]]
    ends = [datetime.fromisoformat(step["completed_at"]) for step in result["timing"]]
    return (
        min(starts).astimezone().replace(tzinfo=None),
        max(ends).astimezone().replace(tzinfo=None),
    )


def dbt_lines(
    run_results: dict[str, Any],
    manifest: dict[str, Any],
    count_rows: Callable[[str, str], int],
    pipeline: str,
    etape: str,
    now: datetime,
) -> list[JournalLine]:
    """Build one journal line per table fed by a dbt run.

    Args:
        run_results: The content of target/run_results.json.
        manifest: The content of target/manifest.json, from the same run.
        count_rows: Gives the number of rows of a (schema, table), for lignes_traitees.
        pipeline: The pipeline name (the Airflow dag_id).
        etape: The step name (the Airflow task_id).
        now: The date_traitement of this run.

    Returns:
        The lines in execution order: ok, error (the table or one of its tests failed) or
        skip (dbt did not build it, because of an earlier failure).
    """
    results = run_results["results"]
    failed = _failed_tests(results, manifest)
    lines = []
    for result in results:
        unique_id = result["unique_id"]
        node = manifest["nodes"][unique_id]
        if node["resource_type"] == "test" or node["config"]["materialized"] == "view":
            continue
        source = _relation(manifest, SOURCES[unique_id])
        statut: Statut = "ok"
        lues = 0
        if result["status"] == "success":
            lues = count_rows(*source)
            message = f"écrites : {result['adapter_response'].get('rows_affected', 0)}"
            if unique_id in failed:
                statut = "error"
                message += f" ; tests en échec : {', '.join(failed[unique_id])}"
        elif result["status"] == "skipped":
            statut = "skip"
            message = "non construit : échec d'une étape précédente"
        else:
            statut = "error"
            # On one line: dbt messages span several.
            message = f"échec : {' '.join((result['message'] or '').split())}"
        debut, fin = _local_times(result, now)
        lines.append(
            JournalLine(
                date_traitement=now,
                pipeline=pipeline,
                etape=etape,
                fichier_entree=".".join(source),
                cible=".".join(_relation(manifest, unique_id)),
                heure_debut=debut,
                heure_fin=fin,
                lignes_traitees=lues,
                lignes_rejetees=0,
                statut=statut,
                message=message,
            )
        )
    return lines


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Read the command line.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        The parsed options: target_dir, target, journal, pipeline, etape.
    """
    parser = argparse.ArgumentParser(
        prog="python -m etl.dbt_journal", description="Journal the last dbt run."
    )
    parser.add_argument("--target-dir", type=Path, default=Path("target"), help="dbt artifacts")
    parser.add_argument("--target", default="dbname=novashop_olap", help="libpq string, OLAP")
    parser.add_argument("--journal", type=Path, default=Path("data/etl_log.csv"))
    parser.add_argument("--pipeline", default="etl2", help="journal pipeline name (the dag_id)")
    parser.add_argument("--etape", default="dbt_build", help="step name (the task_id)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Append the lines of the last dbt run to the journal.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        0: the lines are written, whatever their status (dbt itself reports its failures).
    """
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s"
    )
    run_results = json.loads((args.target_dir / "run_results.json").read_text(encoding="utf-8"))
    manifest = json.loads((args.target_dir / "manifest.json").read_text(encoding="utf-8"))
    with psycopg.connect(args.target) as conn:

        def count_rows(schema: str, table: str) -> int:
            query = sql.SQL("select count(*) from {}").format(sql.Identifier(schema, table))
            row = conn.execute(query).fetchone()
            return row[0] if row else 0

        lines = dbt_lines(
            run_results, manifest, count_rows, args.pipeline, args.etape, datetime.now()
        )
    for line in lines:
        append_journal(args.journal, line)
        logger.info(
            "%s: %s, read %d, %s", line.cible, line.statut, line.lignes_traitees, line.message
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
