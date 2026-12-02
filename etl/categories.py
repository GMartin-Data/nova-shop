"""Business rules for categories.csv: pure functions on DataFrames, no database access."""

from __future__ import annotations

import pandas as pd

from etl.rules import deduplicate, is_integer_text, parse_timestamp, split_on_motif, strip_to_null

# Columns of categories.csv, in file order.
CSV_COLUMNS = ("categorie_id", "libelle", "updated_at")


def clean_categories(categories: pd.DataFrame) -> pd.DataFrame:
    """Trim every value; an empty one becomes a null. The case of libelle is kept.

    Args:
        categories: One row per CSV line, every value read as text.

    Returns:
        The same rows, cleaned.
    """
    return strip_to_null(categories, CSV_COLUMNS)


def type_categories(categories: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Type categorie_id and updated_at; reject the lines that do not convert.

    Args:
        categories: Cleaned rows, with numero_ligne.

    Returns:
        (typed, rejects): typed rows, and rejected rows with a motif.
    """
    kept, rejects = split_on_motif(
        categories,
        [
            (~is_integer_text(categories["categorie_id"]), "categorie_id_invalide"),
            (parse_timestamp(categories["updated_at"]).isna(), "updated_at_invalide"),
        ],
    )
    typed = kept.assign(
        categorie_id=kept["categorie_id"].astype("int64"),
        updated_at=parse_timestamp(kept["updated_at"]),
    )
    return typed, rejects


def deduplicate_categories(categories: pd.DataFrame) -> pd.DataFrame:
    """Keep one row per categorie_id: the most recent updated_at, then the last line.

    Args:
        categories: Typed rows, with numero_ligne.

    Returns:
        One row per categorie_id, in file order.
    """
    return deduplicate(categories, "categorie_id")


def validate_categories(categories: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reject categories without a libelle.

    Args:
        categories: Typed, deduplicated rows, with numero_ligne.

    Returns:
        (valid, rejects): valid rows, and rejected rows with a motif.
    """
    return split_on_motif(categories, [(categories["libelle"].isna(), "libelle_manquant")])
