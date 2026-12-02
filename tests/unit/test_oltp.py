"""Conversion of typed clients to database rows, without a database (synthetic CSV lines)."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from etl.clients import clean_clients, type_clients
from etl.oltp import client_rows
from etl.reading import read_batch_file

HEADER = "client_id,nom,prenom,email,telephone,adresse,ville,code_postal,date_naissance,updated_at"
FULL_LINE = (
    "1,DUPONT,Jean,jean@exemple.fr,06 12,1 rue des Lilas,Nice,06000,1990-05-01,2024-01-10 08:00:00"
)
NOW = datetime(2026, 12, 2, 14, 30)


def typed_clients(tmp_path: Path, *lines: str) -> pd.DataFrame:
    """Write synthetic client lines to a CSV file, then read, clean and type them."""
    path = tmp_path / "clients.csv"
    path.write_text("\n".join([HEADER, *lines]) + "\n", encoding="utf-8")
    typed, rejects = type_clients(clean_clients(read_batch_file(path)))
    assert rejects.empty, "the test lines should all be convertible"
    return typed


def test_row_has_the_values_in_column_order_then_now(tmp_path: Path) -> None:
    rows = client_rows(typed_clients(tmp_path, FULL_LINE), NOW)

    assert rows == [
        (
            1,
            "DUPONT",
            "Jean",
            "jean@exemple.fr",
            "06 12",
            "1 rue des Lilas",
            "Nice",
            "06000",
            date(1990, 5, 1),
            datetime(2024, 1, 10, 8, 0),
            NOW,
        )
    ]


def test_row_holds_plain_python_types(tmp_path: Path) -> None:
    (row,) = client_rows(typed_clients(tmp_path, FULL_LINE), NOW)

    # type(...) is, not isinstance: a pandas Timestamp is also a datetime and a date.
    assert [type(value) for value in row] == [int, *([str] * 7), date, datetime, datetime]


def test_missing_values_become_none(tmp_path: Path) -> None:
    line = "1,DUPONT,Jean,jean@exemple.fr,,,,,,2024-01-10 08:00:00"

    (row,) = client_rows(typed_clients(tmp_path, line), NOW)

    # telephone, adresse, ville, code_postal, date_naissance
    assert row[4:9] == (None, None, None, None, None)
