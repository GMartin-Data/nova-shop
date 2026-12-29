"""Entry point: python -m etl --lot lot1 [--fichier clients].

Connection by the standard libpq variables (PGHOST, PGPORT, PGDATABASE, PGUSER); the password
comes from ~/.pgpass, never from the command line.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from etl.journal import journal_sigterm
from etl.pipeline import STEPS, run_step


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Read the command line.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        The parsed options: lot, fichier, data_dir, journal, pipeline.
    """
    parser = argparse.ArgumentParser(prog="python -m etl", description="ETL 1: CSV batch to OLTP.")
    parser.add_argument("--lot", required=True, help="batch folder under --data-dir, e.g. lot1")
    parser.add_argument(
        "--fichier",
        choices=[step.etape for step in STEPS],
        help="load this file only (one Airflow task per file); default: every file, in order",
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--journal", type=Path, default=Path("data/etl_log.csv"))
    parser.add_argument("--pipeline", default="etl1", help="journal pipeline name (the dag_id)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Load a batch; stop at the first failing file.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        0 when every step is ok or skip, 1 after a failure (already journaled).
    """
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s"
    )
    journal_sigterm()
    now = datetime.now()  # read once: the date_traitement of every table and journal line
    steps = [step for step in STEPS if args.fichier in (None, step.etape)]
    try:
        for step in steps:
            run_step(step, args.lot, args.data_dir, args.journal, args.pipeline, now)
    except Exception:
        # Later files depend on earlier ones: stop here; the error line is in the journal.
        logging.getLogger(__name__).exception("batch %s stopped", args.lot)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
