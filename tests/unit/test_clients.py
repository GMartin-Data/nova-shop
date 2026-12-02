"""Client rules, on synthetic rows only (never copied from the real batches)."""

from __future__ import annotations

import pandas as pd
import pytest

from etl.clients import clean_clients, deduplicate_clients


def raw_client(**overrides: str) -> dict[str, str]:
    """One valid client line as read from the CSV (all text), with some values overridden."""
    row = {
        "client_id": "1",
        "nom": "DUPONT",
        "prenom": "Jean",
        "email": "jean.dupont@exemple.fr",
        "telephone": "06 12 34 56 78",
        "adresse": "1 rue des Lilas",
        "ville": "Nice",
        "code_postal": "06000",
        "date_naissance": "1990-05-01",
        "updated_at": "2024-01-10 08:00:00",
    }
    # A typo would add a column instead of replacing one, and a test could pass for nothing.
    unknown = overrides.keys() - row.keys()
    assert not unknown, f"unknown columns: {unknown}"
    return row | overrides


def clean_one(**overrides: str) -> pd.Series:
    """Clean a single raw client line and return the cleaned row."""
    return clean_clients(pd.DataFrame([raw_client(**overrides)])).iloc[0]


@pytest.mark.parametrize("telephone", ["", "   "])
def test_empty_or_blank_telephone_becomes_null(telephone: str) -> None:
    assert pd.isna(clean_one(telephone=telephone)["telephone"])


def test_any_empty_value_becomes_null() -> None:
    assert pd.isna(clean_one(adresse="")["adresse"])


def test_email_is_trimmed_and_lowercased() -> None:
    assert clean_one(email=" JEAN.DUPONT@EXEMPLE.FR ")["email"] == "jean.dupont@exemple.fr"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("  dupont ", "DUPONT"), ("le  goff", "LE GOFF"), ("Lefèvre", "LEFÈVRE")],
)
def test_nom_is_trimmed_collapsed_and_uppercased(raw: str, expected: str) -> None:
    assert clean_one(nom=raw)["nom"] == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(" jean-pierre ", "Jean-Pierre"), ("ÉLODIE", "Élodie"), ("marie  claire", "Marie Claire")],
)
def test_prenom_gets_initial_capitals(raw: str, expected: str) -> None:
    assert clean_one(prenom=raw)["prenom"] == expected


def test_code_postal_keeps_leading_zero() -> None:
    assert clean_one(code_postal="06000")["code_postal"] == "06000"


def test_cleaning_never_drops_a_row() -> None:
    raw = pd.DataFrame([raw_client(client_id="1", telephone=""), raw_client(client_id="2")])

    assert len(clean_clients(raw)) == 2


def make_clients(*rows: tuple[int, int, str, str]) -> pd.DataFrame:
    """Build a typed clients frame from (numero_ligne, client_id, ville, updated_at) tuples."""
    return pd.DataFrame(
        {
            "numero_ligne": [row[0] for row in rows],
            "client_id": [row[1] for row in rows],
            "ville": [row[2] for row in rows],
            "updated_at": [pd.Timestamp(row[3]) for row in rows],
        }
    )


def test_exact_duplicate_is_kept_once() -> None:
    clients = make_clients(
        (2, 1, "Lyon", "2024-01-10 08:00:00"),
        (3, 1, "Lyon", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert result["client_id"].tolist() == [1]


def test_most_recent_updated_at_wins() -> None:
    clients = make_clients(
        (2, 1, "Paris", "2024-03-01 09:00:00"),
        (3, 1, "Lyon", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert result["ville"].tolist() == ["Paris"]


def test_equal_updated_at_keeps_last_line_of_file() -> None:
    clients = make_clients(
        (2, 1, "Lyon", "2024-01-10 08:00:00"),
        (3, 1, "Nice", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert result["ville"].tolist() == ["Nice"]
    assert result["numero_ligne"].tolist() == [3]


def test_distinct_clients_are_untouched() -> None:
    clients = make_clients(
        (2, 1, "Lyon", "2024-01-10 08:00:00"),
        (3, 2, "Nice", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert sorted(result["client_id"].tolist()) == [1, 2]
