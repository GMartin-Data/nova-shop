"""Business rules for produits.csv: pure functions on DataFrames, no database access."""

from __future__ import annotations

from collections.abc import Collection
from decimal import Decimal

import pandas as pd

from etl.rules import deduplicate, is_integer_text, parse_timestamp, split_on_motif, strip_to_null

# Columns of produits.csv, in file order.
CSV_COLUMNS = ("produit_id", "libelle", "categorie_id", "prix", "updated_at")

# 0, 1 or 2 decimals with a dot (49, 49.9, 49.90): numeric(10, 2) would round a third one.
PRIX_PATTERN = r"[0-9]+(\.[0-9]{1,2})?"


def clean_produits(produits: pd.DataFrame) -> pd.DataFrame:
    """Trim every value; an empty one becomes a null. The case of libelle is kept.

    Args:
        produits: One row per CSV line, every value read as text.

    Returns:
        The same rows, cleaned.
    """
    return strip_to_null(produits, CSV_COLUMNS)


def type_produits(produits: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Type produit_id, categorie_id, prix and updated_at; reject what does not convert.

    Args:
        produits: Cleaned rows, with numero_ligne.

    Returns:
        (typed, rejects): typed rows (prix as Decimal), and rejected rows with a motif.
    """
    kept, rejects = split_on_motif(
        produits,
        [
            (~is_integer_text(produits["produit_id"]), "produit_id_invalide"),
            (~is_integer_text(produits["categorie_id"]), "categorie_id_invalide"),
            (~produits["prix"].str.fullmatch(PRIX_PATTERN), "prix_invalide"),
            (parse_timestamp(produits["updated_at"]).isna(), "updated_at_invalide"),
        ],
    )
    typed = kept.assign(
        produit_id=kept["produit_id"].astype("int64"),
        categorie_id=kept["categorie_id"].astype("int64"),
        prix=kept["prix"].map(Decimal).astype(object),  # exact, never a float
        updated_at=parse_timestamp(kept["updated_at"]),
    )
    return typed, rejects


def deduplicate_produits(produits: pd.DataFrame) -> pd.DataFrame:
    """Keep one row per produit_id: the most recent updated_at, then the last line.

    Args:
        produits: Typed rows, with numero_ligne.

    Returns:
        One row per produit_id, in file order.
    """
    return deduplicate(produits, "produit_id")


def validate_produits(
    produits: pd.DataFrame, categorie_ids: Collection[int]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reject products without a libelle, with an unknown category or a price not above zero.

    Args:
        produits: Typed, deduplicated rows, with numero_ligne.
        categorie_ids: The categories that exist in the database, read by the caller.

    Returns:
        (valid, rejects): valid rows, and rejected rows with a motif.
    """
    return split_on_motif(
        produits,
        [
            (produits["libelle"].isna(), "libelle_manquant"),
            (~produits["categorie_id"].isin(list(categorie_ids)), "categorie_inconnue"),
            (produits["prix"] <= 0, "prix_invalide"),
        ],
    )
