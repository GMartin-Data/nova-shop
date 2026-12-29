"""Raw copy of the OLTP tables into the warehouse: python -m etl.warehouse.

First step of ETL 2: each table of oltp is copied whole into oltp_src, where dbt starts from.
Server and user by the standard libpq variables (PGHOST, PGPORT, PGUSER), password from
~/.pgpass. The two databases are two connection strings: moving one to another server
changes an option, not the code.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql

from etl.journal import JournalLine, Statut, append_journal, journal_sigterm
from etl.oltp import CATEGORIE_COLUMNS, CLIENT_COLUMNS, PRODUIT_COLUMNS, VENTE_COLUMNS

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RawTable:
    """A table present under the same name and columns in oltp and in oltp_src."""

    name: str
    columns: tuple[str, ...]


# The rejects stay in production: they are not sales data.
RAW_TABLES = (
    RawTable("categories", (*CATEGORIE_COLUMNS, "date_traitement")),
    RawTable("produits", (*PRODUIT_COLUMNS, "date_traitement")),
    RawTable("clients", (*CLIENT_COLUMNS, "date_traitement")),
    RawTable("ventes", (*VENTE_COLUMNS, "date_traitement")),
)


def _column_list(table: RawTable) -> sql.Composed:
    return sql.SQL(", ").join(sql.Identifier(column) for column in table.columns)


def copy_to_statement(table: RawTable) -> sql.Composed:
    """Build the statement that reads a table of production.

    Args:
        table: The table to copy.

    Returns:
        A copy ... to stdout statement on schema oltp.
    """
    return sql.SQL("copy {} ({}) to stdout").format(
        sql.Identifier("oltp", table.name), _column_list(table)
    )


def copy_from_statement(table: RawTable) -> sql.Composed:
    """Build the statement that fills the raw copy of a table.

    Args:
        table: The table to copy.

    Returns:
        A copy ... from stdin statement on schema oltp_src.
    """
    return sql.SQL("copy {} ({}) from stdin").format(
        sql.Identifier("oltp_src", table.name), _column_list(table)
    )


def replace_raw_table(
    source: psycopg.Connection, target: psycopg.Connection, table: RawTable
) -> int:
    """Empty the raw copy of a table and fill it again from production.

    Args:
        source: An open connection to the production database.
        target: An open connection to the warehouse; the caller commits, so that a failure
            leaves the previous copy in place.
        table: The table to copy.

    Returns:
        The number of rows copied.
    """
    with source.cursor() as reader, target.cursor() as writer:
        # truncate, not drop: the dbt views read this table.
        writer.execute(sql.SQL("truncate table {}").format(sql.Identifier("oltp_src", table.name)))
        with (
            reader.copy(copy_to_statement(table)) as rows,
            writer.copy(copy_from_statement(table)) as copy,
        ):
            for data in rows:
                copy.write(data)
        return writer.rowcount


def copy_table(
    table: RawTable,
    source: str,
    target: str,
    journal: Path,
    pipeline: str,
    etape: str,
    now: datetime,
) -> None:
    """Copy one table in its own transaction and write its journal line.

    On failure, the previous copy is kept, an error line is journaled and the exception is
    raised again, so that the caller (and Airflow) see the failure.

    Args:
        table: The table to copy.
        source: The connection string of the production database.
        target: The connection string of the warehouse.
        journal: The journal file.
        pipeline: The pipeline name (the Airflow dag_id).
        etape: The step name (the Airflow task_id).
        now: The date_traitement of this run, the same for every table.
    """
    debut = datetime.now()

    def journal_line(statut: Statut, lues: int, message: str) -> None:
        append_journal(
            journal,
            JournalLine(
                date_traitement=now,
                pipeline=pipeline,
                etape=etape,
                fichier_entree=f"oltp.{table.name}",  # a source table stands for the file
                cible=f"oltp_src.{table.name}",
                heure_debut=debut,
                heure_fin=datetime.now(),
                lignes_traitees=lues,
                lignes_rejetees=0,
                statut=statut,
                message=message,
            ),
        )

    try:
        with psycopg.connect(source) as reading, psycopg.connect(target) as writing:
            copiees = replace_raw_table(reading, writing, table)
    except Exception as exc:
        journal_line("error", 0, f"échec : {type(exc).__name__} : {exc}")
        logger.error("%s: error, %s", table.name, exc)
        raise
    journal_line("ok", copiees, f"écrites : {copiees}")
    logger.info("%s: ok, copied %d", table.name, copiees)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Read the command line.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        The parsed options: source, target, journal, pipeline, etape.
    """
    parser = argparse.ArgumentParser(
        prog="python -m etl.warehouse", description="ETL 2, first step: OLTP to oltp_src."
    )
    parser.add_argument("--source", default="dbname=novashop_oltp", help="libpq string, OLTP")
    parser.add_argument("--target", default="dbname=novashop_olap", help="libpq string, OLAP")
    parser.add_argument("--journal", type=Path, default=Path("data/etl_log.csv"))
    parser.add_argument("--pipeline", default="etl2", help="journal pipeline name (the dag_id)")
    parser.add_argument("--etape", default="el_oltp_to_olap", help="step name (the task_id)")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Copy the four tables; stop at the first failing one.

    Args:
        argv: The arguments, without the program name; None reads sys.argv.

    Returns:
        0 when every table is copied, 1 after a failure (already journaled).
    """
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s"
    )
    journal_sigterm()
    now = datetime.now()  # read once: the same date_traitement on every journal line
    try:
        for table in RAW_TABLES:
            copy_table(
                table, args.source, args.target, args.journal, args.pipeline, args.etape, now
            )
    except Exception:
        logger.exception("raw copy stopped")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
