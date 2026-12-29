"""The raw copy OLTP to warehouse: statements and failure path, without a database."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import psycopg
import pytest

from etl.warehouse import RAW_TABLES, RawTable, copy_from_statement, copy_table, copy_to_statement

NOW = datetime(2026, 12, 30, 10, 0)
TABLE = RawTable("categories", ("categorie_id", "libelle"))


def test_the_four_business_tables_are_copied_and_not_the_rejects() -> None:
    assert [table.name for table in RAW_TABLES] == ["categories", "produits", "clients", "ventes"]


def test_every_table_keeps_its_date_traitement() -> None:
    assert all(table.columns[-1] == "date_traitement" for table in RAW_TABLES)


def test_both_statements_name_the_columns_in_the_same_order() -> None:
    # Named on both sides: the copy does not depend on the column order of the tables.
    read = copy_to_statement(TABLE).as_string(None)
    write = copy_from_statement(TABLE).as_string(None)

    assert read == 'copy "oltp"."categories" ("categorie_id", "libelle") to stdout'
    assert write == 'copy "oltp_src"."categories" ("categorie_id", "libelle") from stdin'


def test_failure_is_journaled_then_raised(tmp_path: Path) -> None:
    journal = tmp_path / "etl_log.csv"
    unreachable = f"host={tmp_path} dbname=absent"  # no socket in this folder

    with pytest.raises(psycopg.OperationalError):
        copy_table(TABLE, unreachable, unreachable, journal, "etl2", "copie", NOW)

    with journal.open(encoding="utf-8", newline="") as file:
        (row,) = csv.DictReader(file)
    assert (row["pipeline"], row["etape"], row["statut"]) == ("etl2", "copie", "error")
    assert (row["fichier_entree"], row["cible"]) == ("oltp.categories", "oltp_src.categories")
    assert row["message"].startswith("échec : OperationalError")
