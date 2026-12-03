"""Client rules, on synthetic rows only (never copied from the real batches)."""

from __future__ import annotations

import pandas as pd
import pytest

from etl.clients import clean_clients, deduplicate_clients, type_clients, validate_clients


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


def cleaned(*rows: dict[str, str]) -> pd.DataFrame:
    """Clean raw client lines and number them as in the file (line 1 is the header)."""
    frame = clean_clients(pd.DataFrame(list(rows)))
    frame.insert(0, "numero_ligne", range(2, 2 + len(frame)))
    return frame


def test_valid_line_is_typed_and_not_rejected() -> None:
    typed, rejects = type_clients(cleaned(raw_client()))

    assert rejects.empty
    row = typed.iloc[0]
    assert row["client_id"] == 1
    assert row["updated_at"] == pd.Timestamp("2024-01-10 08:00:00")
    assert row["date_naissance"] == pd.Timestamp("1990-05-01")


def test_client_id_becomes_an_integer_column() -> None:
    typed, _ = type_clients(cleaned(raw_client()))

    assert pd.api.types.is_integer_dtype(typed["client_id"])


@pytest.mark.parametrize("client_id", ["", "abc", "1.5", "-3", "2147483648"])  # last: > integer
def test_invalid_client_id_is_rejected(client_id: str) -> None:
    typed, rejects = type_clients(cleaned(raw_client(client_id=client_id)))

    assert typed.empty
    assert rejects["motif"].tolist() == ["client_id_invalide"]


def test_largest_client_id_of_the_column_type_is_typed() -> None:
    typed, rejects = type_clients(cleaned(raw_client(client_id="2147483647")))

    assert rejects.empty
    assert typed.iloc[0]["client_id"] == 2147483647


@pytest.mark.parametrize(
    "updated_at", ["", "10/01/2024 08:00:00", "2024-01-10", "2024-02-30 08:00:00"]
)
def test_invalid_updated_at_is_rejected(updated_at: str) -> None:
    typed, rejects = type_clients(cleaned(raw_client(updated_at=updated_at)))

    assert typed.empty
    assert rejects["motif"].tolist() == ["updated_at_invalide"]


@pytest.mark.parametrize("date_naissance", ["01/05/1990", "1990-02-30"])
def test_invalid_date_naissance_is_rejected(date_naissance: str) -> None:
    typed, rejects = type_clients(cleaned(raw_client(date_naissance=date_naissance)))

    assert typed.empty
    assert rejects["motif"].tolist() == ["date_naissance_invalide"]


def test_missing_date_naissance_stays_null() -> None:
    typed, rejects = type_clients(cleaned(raw_client(date_naissance="")))

    assert rejects.empty
    assert pd.isna(typed.iloc[0]["date_naissance"])


def test_only_the_first_motif_is_kept() -> None:
    _, rejects = type_clients(cleaned(raw_client(client_id="abc", updated_at="hier")))

    assert rejects["motif"].tolist() == ["client_id_invalide"]


def test_reject_keeps_line_number_and_text_values() -> None:
    clients = cleaned(raw_client(client_id="1"), raw_client(client_id="2", updated_at="hier"))

    _, rejects = type_clients(clients)

    reject = rejects.iloc[0]
    assert reject["numero_ligne"] == 3
    assert reject["client_id"] == "2"
    assert reject["updated_at"] == "hier"


def test_every_line_is_either_typed_or_rejected() -> None:
    clients = cleaned(
        raw_client(client_id="1"), raw_client(client_id="x"), raw_client(client_id="3")
    )

    typed, rejects = type_clients(clients)

    lines = typed["numero_ligne"].tolist() + rejects["numero_ligne"].tolist()
    assert sorted(lines) == [2, 3, 4]


def typed(*rows: dict[str, str]) -> pd.DataFrame:
    """Clean and type raw client lines that are all convertible."""
    frame, rejects = type_clients(cleaned(*rows))
    assert rejects.empty, "the test data should only test the validations"
    return frame


def test_valid_line_is_kept() -> None:
    valid, rejects = validate_clients(typed(raw_client()))

    assert rejects.empty
    assert valid["client_id"].tolist() == [1]


@pytest.mark.parametrize(
    ("column", "motif"), [("nom", "nom_manquant"), ("prenom", "prenom_manquant")]
)
def test_missing_nom_or_prenom_is_rejected(column: str, motif: str) -> None:
    valid, rejects = validate_clients(typed(raw_client(**{column: " "})))

    assert valid.empty
    assert rejects["motif"].tolist() == [motif]


@pytest.mark.parametrize(
    "email",
    [
        "",
        "jean.dupont",
        "jean.dupont@exemple",
        "jean dupont@exemple.fr",
        "jean@@exemple.fr",
        "jean@dupont@exemple.fr",
    ],
)
def test_invalid_email_is_rejected(email: str) -> None:
    valid, rejects = validate_clients(typed(raw_client(email=email)))

    assert valid.empty
    assert rejects["motif"].tolist() == ["email_invalide"]


def test_email_with_accents_is_accepted() -> None:
    valid, rejects = validate_clients(typed(raw_client(email="élodie.lefèvre@exemple.fr")))

    assert rejects.empty
    assert valid["email"].tolist() == ["élodie.lefèvre@exemple.fr"]


@pytest.mark.parametrize("code_postal", ["6000", "060000", "06 000", "2A004", "AB123"])
def test_invalid_code_postal_is_rejected(code_postal: str) -> None:
    valid, rejects = validate_clients(typed(raw_client(code_postal=code_postal)))

    assert valid.empty
    assert rejects["motif"].tolist() == ["code_postal_invalide"]


def test_missing_code_postal_stays_null() -> None:
    valid, rejects = validate_clients(typed(raw_client(code_postal="")))

    assert rejects.empty
    assert pd.isna(valid.iloc[0]["code_postal"])


def test_only_the_first_validation_motif_is_kept() -> None:
    _, rejects = validate_clients(typed(raw_client(nom="", email="jean.dupont")))

    assert rejects["motif"].tolist() == ["nom_manquant"]


def test_every_line_is_either_valid_or_rejected() -> None:
    clients = typed(
        raw_client(client_id="1"),
        raw_client(client_id="2", email="jean.dupont"),
        raw_client(client_id="3"),
    )

    valid, rejects = validate_clients(clients)

    assert valid["numero_ligne"].tolist() == [2, 4]
    assert rejects["numero_ligne"].tolist() == [3]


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
