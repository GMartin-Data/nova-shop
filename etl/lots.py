"""Which batch to load: python -m etl.lots choose | mark, first and last tasks of the DAG.

A batch is recorded in oltp_src.lots_charges once the whole chain has succeeded, snapshot
included. Loading a batch before the previous one is in the snapshots would lose its history.
The record lives in the warehouse, not in the journal: it disappears with the history it
describes when the databases are rebuilt from zero.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from collections.abc import Collection, Sequence
from datetime import datetime
from pathlib import Path

import psycopg

from etl.journal import JournalLine, append_journal, journal_sigterm

logger = logging.getLogger(__name__)

LOT_NAME = re.compile(r"lot(\d+)")


def available_lots(data_dir: Path) -> list[str]:
    """List the batch folders (lot1, lot2...), in numeric order.

    Args:
        data_dir: The folder that holds the batches.

    Returns:
        The folder names; lot10 comes after lot2.
    """
    numbers = {
        path.name: int(match[1])
        for path in data_dir.iterdir()
        if path.is_dir() and (match := LOT_NAME.fullmatch(path.name))
    }
    return sorted(numbers, key=lambda name: numbers[name])


def choose_lot(available: Sequence[str], loaded: Collection[str]) -> str:
    """Choose the batch of a run started without one.

    Args:
        available: The batches received, in order.
        loaded: The batches whose whole chain has succeeded.

    Returns:
        The first batch not loaded, or the last one if all are (replaying it changes nothing).

    Raises:
        ValueError: There is no batch.
    """
    if not available:
        raise ValueError("no batch folder (lot1, lot2...) in the data folder")
    return next((lot for lot in available if lot not in loaded), available[-1])


def loaded_lots(conn: psycopg.Connection) -> set[str]:
    """Read the batches already in the warehouse.

    Args:
        conn: An open connection to the warehouse.

    Returns:
        The names of the loaded batches.
    """
    return {row[0] for row in conn.execute("select lot from oltp_src.lots_charges")}


def mark_loaded(conn: psycopg.Connection, lot: str, now: datetime) -> None:
    """Record a batch whose whole chain has succeeded; a replay keeps the first date.

    Args:
        conn: An open connection to the warehouse; the caller commits.
        lot: The batch, for example "lot1".
        now: The time of the record.
    """
    conn.execute(
        "insert into oltp_src.lots_charges (lot, date_traitement) values (%s, %s)"
        " on conflict (lot) do nothing",
        (lot, now),
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Read the command line.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        The parsed options: action, lot, data_dir, target, journal, pipeline, etape.
    """
    parser = argparse.ArgumentParser(prog="python -m etl.lots", description="Batch to load.")
    parser.add_argument("action", choices=["choose", "mark"])
    parser.add_argument("--lot", default="", help="choose: impose this batch; mark: required")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--target", default="dbname=novashop_olap", help="libpq string, OLAP")
    parser.add_argument("--journal", type=Path, default=Path("data/etl_log.csv"))
    parser.add_argument("--pipeline", default="lots", help="journal pipeline name (the dag_id)")
    parser.add_argument("--etape", default="lots", help="step name (the task_id)")
    args = parser.parse_args(argv)
    if args.action == "mark" and not args.lot:
        parser.error("mark needs --lot")
    return args


def run_action(args: argparse.Namespace) -> None:
    """Print the batch to load, alone on the last line (read by Airflow), or record it.

    Args:
        args: The parsed options.
    """
    if args.action == "mark":
        with psycopg.connect(args.target) as conn:
            mark_loaded(conn, args.lot, datetime.now())
        logger.info("%s: whole chain done", args.lot)
        return
    lot = args.lot
    if not lot:
        with psycopg.connect(args.target) as conn:
            lot = choose_lot(available_lots(args.data_dir), loaded_lots(conn))
    print(lot)


def main(argv: Sequence[str] | None = None) -> int:
    """Choose or record a batch; only a failure is journaled, a success moves no data.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        0, or 1 after a failure (already journaled).
    """
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s"
    )
    journal_sigterm()
    debut = datetime.now()
    try:
        run_action(args)
    except Exception as exc:
        append_journal(
            args.journal,
            JournalLine(
                date_traitement=debut,
                pipeline=args.pipeline,
                etape=args.etape,
                fichier_entree=str(args.data_dir),
                cible="oltp_src.lots_charges",
                heure_debut=debut,
                heure_fin=datetime.now(),
                lignes_traitees=0,
                lignes_rejetees=0,
                statut="error",
                message=f"échec : {type(exc).__name__} : {exc}",
            ),
        )
        logger.exception("batch not chosen or not recorded")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
