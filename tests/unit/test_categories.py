"""Category rules, on synthetic rows only."""

from __future__ import annotations

import pandas as pd
import pytest

from etl.categories import (
    clean_categories,
    deduplicate_categories,
    type_categories,
    validate_categories,
)


def raw_categorie(**overrides: str) -> dict[str, str]:
    """One valid category line as read from the CSV (all text), with some values overridden."""
    row = {"categorie_id": "1", "libelle": "Maison", "updated_at": "2024-01-10 08:00:00"}
    unknown = overrides.keys() - row.keys()
    assert not unknown, f"unknown columns: {unknown}"
    return row | overrides


def cleaned(*rows: dict[str, str]) -> pd.DataFrame:
    """Clean raw category lines and number them as in the file (line 1 is the header)."""
    frame = clean_categories(pd.DataFrame(list(rows)))
    frame.insert(0, "numero_ligne", range(2, 2 + len(frame)))
    return frame


@pytest.mark.parametrize(
    ("raw", "expected"), [("  Sport et loisirs ", "Sport et loisirs"), ("jardin", "jardin")]
)
def test_libelle_is_trimmed_and_keeps_its_case(raw: str, expected: str) -> None:
    assert cleaned(raw_categorie(libelle=raw)).iloc[0]["libelle"] == expected


def test_valid_line_is_typed() -> None:
    typed, rejects = type_categories(cleaned(raw_categorie()))

    assert rejects.empty
    assert typed.iloc[0]["categorie_id"] == 1
    assert pd.api.types.is_integer_dtype(typed["categorie_id"])
    assert typed.iloc[0]["updated_at"] == pd.Timestamp("2024-01-10 08:00:00")


@pytest.mark.parametrize(
    ("overrides", "motif"),
    [
        ({"categorie_id": ""}, "categorie_id_invalide"),
        ({"categorie_id": "abc"}, "categorie_id_invalide"),
        ({"categorie_id": "1.5"}, "categorie_id_invalide"),
        ({"categorie_id": "2147483648"}, "categorie_id_invalide"),  # beyond integer
        ({"updated_at": ""}, "updated_at_invalide"),
        ({"updated_at": "10/01/2024 08:00:00"}, "updated_at_invalide"),
    ],
)
def test_unconvertible_line_is_rejected(overrides: dict[str, str], motif: str) -> None:
    typed, rejects = type_categories(cleaned(raw_categorie(**overrides)))

    assert typed.empty
    assert rejects["motif"].tolist() == [motif]


def test_largest_categorie_id_of_the_column_type_is_typed() -> None:
    typed, rejects = type_categories(cleaned(raw_categorie(categorie_id="2147483647")))

    assert rejects.empty
    assert typed.iloc[0]["categorie_id"] == 2147483647


def test_most_recent_category_wins() -> None:
    typed, _ = type_categories(
        cleaned(
            raw_categorie(libelle="Sport et loisirs", updated_at="2024-03-01 09:00:00"),
            raw_categorie(libelle="Sport", updated_at="2024-01-10 08:00:00"),
        )
    )

    assert deduplicate_categories(typed)["libelle"].tolist() == ["Sport et loisirs"]


def test_missing_libelle_is_rejected() -> None:
    typed, _ = type_categories(cleaned(raw_categorie(libelle="  ")))

    valid, rejects = validate_categories(typed)

    assert valid.empty
    assert rejects["motif"].tolist() == ["libelle_manquant"]


def test_valid_category_is_kept() -> None:
    typed, _ = type_categories(cleaned(raw_categorie()))

    valid, rejects = validate_categories(typed)

    assert rejects.empty
    assert valid["categorie_id"].tolist() == [1]
