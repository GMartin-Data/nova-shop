"""Product rules, on synthetic rows only."""

from __future__ import annotations

from decimal import Decimal

import pandas as pd
import pytest

from etl.produits import clean_produits, deduplicate_produits, type_produits, validate_produits

CATEGORIES = {1, 2}  # the categories "in the database" for these tests


def raw_produit(**overrides: str) -> dict[str, str]:
    """One valid product line as read from the CSV (all text), with some values overridden."""
    row = {
        "produit_id": "10",
        "libelle": "Bol en grès",
        "categorie_id": "1",
        "prix": "12.50",
        "updated_at": "2024-01-10 08:00:00",
    }
    unknown = overrides.keys() - row.keys()
    assert not unknown, f"unknown columns: {unknown}"
    return row | overrides


def cleaned(*rows: dict[str, str]) -> pd.DataFrame:
    """Clean raw product lines and number them as in the file (line 1 is the header)."""
    frame = clean_produits(pd.DataFrame(list(rows)))
    frame.insert(0, "numero_ligne", range(2, 2 + len(frame)))
    return frame


def typed(*rows: dict[str, str]) -> pd.DataFrame:
    """Clean and type raw product lines that are all convertible."""
    frame, rejects = type_produits(cleaned(*rows))
    assert rejects.empty, "the test data should only test the validations"
    return frame


def test_libelle_is_trimmed_and_keeps_its_case() -> None:
    assert cleaned(raw_produit(libelle="  bol en grès ")).iloc[0]["libelle"] == "bol en grès"


def test_valid_line_is_typed() -> None:
    row = typed(raw_produit()).iloc[0]

    assert (row["produit_id"], row["categorie_id"]) == (10, 1)
    assert row["updated_at"] == pd.Timestamp("2024-01-10 08:00:00")


@pytest.mark.parametrize(("raw", "expected"), [("12.50", "12.50"), ("49.9", "49.9"), ("7", "7")])
def test_prix_becomes_an_exact_decimal(raw: str, expected: str) -> None:
    prix = typed(raw_produit(prix=raw)).iloc[0]["prix"]

    assert type(prix) is Decimal  # never a float: 0.1 + 0.2 != 0.3 in binary floating point
    assert prix == Decimal(expected)


@pytest.mark.parametrize(
    ("overrides", "motif"),
    [
        ({"produit_id": "abc"}, "produit_id_invalide"),
        ({"categorie_id": ""}, "categorie_id_invalide"),
        ({"categorie_id": "x"}, "categorie_id_invalide"),
        ({"prix": ""}, "prix_invalide"),
        ({"prix": "abc"}, "prix_invalide"),
        ({"prix": "12,50"}, "prix_invalide"),  # decimal comma: not the file format
        ({"prix": "12.345"}, "prix_invalide"),  # rejected, not rounded
        ({"prix": "-5.00"}, "prix_invalide"),
        ({"updated_at": "2024-01-10"}, "updated_at_invalide"),
        # Beyond the column types: integer up to 2147483647, numeric(10, 2) up to 99999999.99.
        ({"produit_id": "2147483648"}, "produit_id_invalide"),
        ({"categorie_id": "2147483648"}, "categorie_id_invalide"),
        ({"prix": "100000000"}, "prix_invalide"),
    ],
)
def test_unconvertible_line_is_rejected(overrides: dict[str, str], motif: str) -> None:
    kept, rejects = type_produits(cleaned(raw_produit(**overrides)))

    assert kept.empty
    assert rejects["motif"].tolist() == [motif]


def test_largest_values_of_the_column_types_are_typed() -> None:
    row = typed(
        raw_produit(produit_id="2147483647", categorie_id="2147483647", prix="99999999.99")
    ).iloc[0]

    assert (row["produit_id"], row["categorie_id"]) == (2147483647, 2147483647)
    assert row["prix"] == Decimal("99999999.99")


def test_most_recent_product_wins() -> None:
    products = typed(
        raw_produit(categorie_id="2", updated_at="2024-03-01 09:00:00"),
        raw_produit(categorie_id="1", updated_at="2024-01-10 08:00:00"),
    )

    assert deduplicate_produits(products)["categorie_id"].tolist() == [2]


def test_valid_product_is_kept() -> None:
    valid, rejects = validate_produits(typed(raw_produit()), CATEGORIES)

    assert rejects.empty
    assert valid["produit_id"].tolist() == [10]


@pytest.mark.parametrize(
    ("overrides", "motif"),
    [
        ({"libelle": " "}, "libelle_manquant"),
        ({"categorie_id": "9"}, "categorie_inconnue"),
        ({"prix": "0"}, "prix_invalide"),
        ({"prix": "0.00"}, "prix_invalide"),
    ],
)
def test_invalid_product_is_rejected(overrides: dict[str, str], motif: str) -> None:
    valid, rejects = validate_produits(typed(raw_produit(**overrides)), CATEGORIES)

    assert valid.empty
    assert rejects["motif"].tolist() == [motif]


def test_only_the_first_product_motif_is_kept() -> None:
    products = typed(raw_produit(libelle="", categorie_id="9", prix="0"))

    _, rejects = validate_produits(products, CATEGORIES)

    assert rejects["motif"].tolist() == ["libelle_manquant"]
