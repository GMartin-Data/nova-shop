"""Conversion of typed clients to database rows, without a database (synthetic CSV lines)."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from etl.clients import clean_clients, deduplicate_clients, type_clients, validate_clients
from etl.oltp import client_rows, rejet_rows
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


def raw_and_rejects(tmp_path: Path, *lines: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run the client rules on synthetic lines; return the raw lines and all the rejects."""
    path = tmp_path / "clients.csv"
    path.write_text("\n".join([HEADER, *lines]) + "\n", encoding="utf-8")
    raw = read_batch_file(path)
    typed, type_rejects = type_clients(clean_clients(raw))
    _, validation_rejects = validate_clients(deduplicate_clients(typed))
    return raw, pd.concat([type_rejects, validation_rejects])


def test_reject_row_keeps_the_raw_text_of_the_line(tmp_path: Path) -> None:
    line = (
        "2,DUPONT,Jean, JEAN.DUPONT ,06 12,1 rue des Lilas,"
        "Nice,06000,1990-05-01,2024-01-10 08:00:00"
    )
    raw, rejects = raw_and_rejects(tmp_path, FULL_LINE, line)

    rows = rejet_rows(raw, rejects, "lot2", "clients.csv", NOW)

    donnees = {
        "client_id": "2",
        "nom": "DUPONT",
        "prenom": "Jean",
        "email": " JEAN.DUPONT ",  # as in the file: not trimmed, not lowercased
        "telephone": "06 12",
        "adresse": "1 rue des Lilas",
        "ville": "Nice",
        "code_postal": "06000",
        "date_naissance": "1990-05-01",
        "updated_at": "2024-01-10 08:00:00",
    }
    assert rows == [("lot2", "clients.csv", 3, donnees, "email_invalide", NOW)]


def test_reject_rows_follow_file_order_across_steps(tmp_path: Path) -> None:
    invalid_email = "1,DUPONT,Jean,jean,,,,,,2024-01-10 08:00:00"  # rejected by the validations
    invalid_id = "x,MARTIN,Paul,paul@exemple.fr,,,,,,2024-01-10 08:00:00"  # rejected by typing
    raw, rejects = raw_and_rejects(tmp_path, invalid_email, invalid_id)

    rows = rejet_rows(raw, rejects, "lot2", "clients.csv", NOW)

    assert [(row[2], row[4]) for row in rows] == [(2, "email_invalide"), (3, "client_id_invalide")]


def test_reject_row_line_number_is_a_plain_int(tmp_path: Path) -> None:
    raw, rejects = raw_and_rejects(
        tmp_path, "x,MARTIN,Paul,paul@exemple.fr,,,,,,2024-01-10 08:00:00"
    )

    (row,) = rejet_rows(raw, rejects, "lot2", "clients.csv", NOW)

    assert type(row[2]) is int


def test_no_reject_gives_no_row(tmp_path: Path) -> None:
    raw, rejects = raw_and_rejects(tmp_path, FULL_LINE)

    assert rejet_rows(raw, rejects, "lot2", "clients.csv", NOW) == []
