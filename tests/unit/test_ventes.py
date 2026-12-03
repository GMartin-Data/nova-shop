"""Sale rules, on synthetic rows only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from etl.ventes import clean_ventes, deduplicate_ventes, type_ventes, validate_ventes

CLIENTS = {1, 2}  # the clients "in the database" for these tests
PRIX = {10: Decimal("12.50"), 11: Decimal("49.9")}  # current prices "in the database"
TODAY = date(2026, 12, 2)


def raw_vente(**overrides: str) -> dict[str, str]:
    """One valid sale line as read from the CSV (all text), with some values overridden."""
    row = {
        "vente_id": "1000",
        "date_vente": "2025-06-01",
        "client_id": "1",
        "produit_id": "10",
        "quantite": "2",
        "montant": "25.00",  # 2 x 12.50
    }
    unknown = overrides.keys() - row.keys()
    assert not unknown, f"unknown columns: {unknown}"
    return row | overrides


def cleaned(*rows: dict[str, str]) -> pd.DataFrame:
    """Clean raw sale lines and number them as in the file (line 1 is the header)."""
    frame = clean_ventes(pd.DataFrame(list(rows)))
    frame.insert(0, "numero_ligne", range(2, 2 + len(frame)))
    return frame


def typed(*rows: dict[str, str]) -> pd.DataFrame:
    """Clean and type raw sale lines that are all convertible."""
    frame, rejects = type_ventes(cleaned(*rows))
    assert rejects.empty, "the test data should not test the typing"
    return frame


def validate(*rows: dict[str, str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean, type and validate raw sale lines against CLIENTS, PRIX and TODAY."""
    return validate_ventes(typed(*rows), CLIENTS, PRIX, TODAY)


# Typing


def test_valid_line_is_typed() -> None:
    row = typed(raw_vente()).iloc[0]

    ids = ("vente_id", "client_id", "produit_id", "quantite")
    assert [row[column] for column in ids] == [1000, 1, 10, 2]
    assert row["date_vente"] == pd.Timestamp("2025-06-01")
    assert type(row["montant"]) is Decimal
    assert row["montant"] == Decimal("25.00")


@pytest.mark.parametrize(
    ("overrides", "motif"),
    [
        ({"vente_id": "abc"}, "vente_id_invalide"),
        ({"date_vente": ""}, "date_vente_invalide"),
        ({"date_vente": "01/06/2025"}, "date_vente_invalide"),
        ({"date_vente": "2025-06-01 10:00:00"}, "date_vente_invalide"),
        ({"date_vente": "2025-02-30"}, "date_vente_invalide"),
        ({"client_id": ""}, "client_id_invalide"),
        ({"produit_id": "x"}, "produit_id_invalide"),
        ({"quantite": "0"}, "quantite_invalide"),
        ({"quantite": "-2"}, "quantite_invalide"),
        ({"quantite": "1.5"}, "quantite_invalide"),
        ({"montant": ""}, "montant_invalide"),
        ({"montant": "25,00"}, "montant_invalide"),
        ({"montant": "25.001"}, "montant_invalide"),
        ({"montant": "-25.00"}, "montant_invalide"),
        # Beyond the column types: integer up to 2147483647, numeric(10, 2) up to 99999999.99.
        ({"vente_id": "2147483648"}, "vente_id_invalide"),
        ({"vente_id": "99999999999999999999"}, "vente_id_invalide"),  # beyond int64 too
        ({"client_id": "2147483648"}, "client_id_invalide"),
        ({"produit_id": "2147483648"}, "produit_id_invalide"),
        ({"quantite": "2147483648"}, "quantite_invalide"),
        ({"montant": "100000000.00"}, "montant_invalide"),
    ],
)
def test_unconvertible_line_is_rejected(overrides: dict[str, str], motif: str) -> None:
    kept, rejects = type_ventes(cleaned(raw_vente(**overrides)))

    assert kept.empty
    assert rejects["motif"].tolist() == [motif]


def test_largest_values_of_the_column_types_are_typed() -> None:
    largest = "2147483647"
    row = typed(
        raw_vente(
            vente_id=largest,
            client_id=largest,
            produit_id=largest,
            quantite=largest,
            montant="99999999.99",
        )
    ).iloc[0]

    assert row["vente_id"] == 2147483647
    assert row["montant"] == Decimal("99999999.99")


# Duplicates


def test_exact_duplicate_is_kept_once_without_reject() -> None:
    kept, rejects = deduplicate_ventes(typed(raw_vente(), raw_vente()))

    assert kept["numero_ligne"].tolist() == [2]
    assert rejects.empty


def test_contradictory_duplicates_are_all_rejected() -> None:
    sales = typed(
        raw_vente(vente_id="1000", quantite="2", montant="25.00"),
        raw_vente(vente_id="1001"),
        raw_vente(vente_id="1000", quantite="3", montant="37.50"),
    )

    kept, rejects = deduplicate_ventes(sales)

    assert kept["vente_id"].tolist() == [1001]
    assert rejects["numero_ligne"].tolist() == [2, 4]
    assert rejects["motif"].tolist() == ["vente_contradictoire"] * 2


# Validations


def test_valid_sale_is_kept() -> None:
    valid, rejects = validate(raw_vente())

    assert rejects.empty
    assert valid["vente_id"].tolist() == [1000]


@pytest.mark.parametrize(
    ("overrides", "motif"),
    [
        ({"client_id": "9"}, "client_inconnu"),
        ({"produit_id": "99"}, "produit_inconnu"),
        ({"date_vente": "2026-12-03"}, "date_future"),  # the day after TODAY
        ({"montant": "30.00"}, "montant_incoherent"),
        ({"montant": "25.02"}, "montant_incoherent"),  # beyond the 0.01 tolerance
        ({"montant": "0"}, "montant_incoherent"),
    ],
)
def test_invalid_sale_is_rejected(overrides: dict[str, str], motif: str) -> None:
    valid, rejects = validate(raw_vente(**overrides))

    assert valid.empty
    assert rejects["motif"].tolist() == [motif]


@pytest.mark.parametrize(
    "overrides",
    [
        {"date_vente": "2026-12-02"},  # TODAY itself is not the future
        {"montant": "25.01"},  # within the 0.01 tolerance
        {"montant": "24.99"},
        {"produit_id": "11", "quantite": "3", "montant": "149.7"},  # 3 x 49.9, one decimal
    ],
)
def test_borderline_sale_is_accepted(overrides: dict[str, str]) -> None:
    valid, rejects = validate(raw_vente(**overrides))

    assert rejects.empty
    assert len(valid) == 1


def test_only_the_first_sale_motif_is_kept() -> None:
    _, rejects = validate(raw_vente(client_id="9", date_vente="2026-12-03", montant="30.00"))

    assert rejects["motif"].tolist() == ["client_inconnu"]
