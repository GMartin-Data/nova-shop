"""Business rules for ventes.csv: pure functions on DataFrames, no database access."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date
from decimal import Decimal

import pandas as pd

from etl.rules import (
    is_integer_text,
    is_money_text,
    parse_date,
    split_on_motif,
    strip_to_null,
    to_decimal,
)

# Columns of ventes.csv, in file order.
CSV_COLUMNS = ("vente_id", "date_vente", "client_id", "produit_id", "quantite", "montant")

# montant must equal quantite x current price, within this tolerance.
TOLERANCE = Decimal("0.01")


def clean_ventes(ventes: pd.DataFrame) -> pd.DataFrame:
    """Trim every value; an empty one becomes a null.

    Args:
        ventes: One row per CSV line, every value read as text.

    Returns:
        The same rows, cleaned.
    """
    return strip_to_null(ventes, CSV_COLUMNS)


def type_ventes(ventes: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Type every column; reject the lines that do not convert.

    Args:
        ventes: Cleaned rows, with numero_ligne.

    Returns:
        (typed, rejects): typed rows (montant as Decimal), and rejected rows with a motif.
    """
    kept, rejects = split_on_motif(
        ventes,
        [
            (~is_integer_text(ventes["vente_id"]), "vente_id_invalide"),
            (parse_date(ventes["date_vente"]).isna(), "date_vente_invalide"),
            (~is_integer_text(ventes["client_id"]), "client_id_invalide"),
            (~is_integer_text(ventes["produit_id"]), "produit_id_invalide"),
            (
                # Above 0 (no leading zero), and within an integer column.
                ~(
                    is_integer_text(ventes["quantite"])
                    & ventes["quantite"].str.fullmatch(r"[1-9][0-9]*")
                ),
                "quantite_invalide",
            ),
            (~is_money_text(ventes["montant"]), "montant_invalide"),
        ],
    )
    typed = kept.assign(
        vente_id=kept["vente_id"].astype("int64"),
        date_vente=parse_date(kept["date_vente"]),
        client_id=kept["client_id"].astype("int64"),
        produit_id=kept["produit_id"].astype("int64"),
        quantite=kept["quantite"].astype("int64"),
        montant=to_decimal(kept["montant"]),  # exact, never a float
    )
    return typed, rejects


def deduplicate_ventes(ventes: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Drop exact duplicates; reject every line of a vente_id that comes with different values.

    A sale has no updated_at: nothing tells which version of a contradictory sale is right.

    Args:
        ventes: Typed rows, with numero_ligne.

    Returns:
        (kept, rejects): one row per vente_id, and the contradictory lines with a motif.
    """
    # Exact duplicates: same values in every column of the file; the first line is kept.
    distinct = ventes.drop_duplicates(subset=list(CSV_COLUMNS), keep="first")
    # A vente_id still present twice now comes with different values: reject all its lines.
    contradictory = distinct["vente_id"].duplicated(keep=False)
    rejects = distinct[contradictory].assign(motif="vente_contradictoire")
    return distinct[~contradictory].reset_index(drop=True), rejects.reset_index(drop=True)


def validate_ventes(
    ventes: pd.DataFrame,
    client_ids: Collection[int],
    prix_par_produit: Mapping[int, Decimal],
    today: date,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reject sales of an unknown client or product, dated in the future, or with a wrong amount.

    Args:
        ventes: Typed, deduplicated rows, with numero_ligne.
        client_ids: The clients that exist in the database, read by the caller.
        prix_par_produit: The current price of each product in the database, read by the caller.
        today: The day of the run (from now), so that the rule stays pure.

    Returns:
        (valid, rejects): valid rows, and rejected rows with a motif.
    """
    # Decimal arithmetic, line by line: exact, unlike float. An unknown product has no price;
    # it is rejected earlier (produit_inconnu), so its amount is not compared.
    montant_incoherent = pd.Series(
        [
            produit in prix_par_produit
            and abs(montant - int(quantite) * prix_par_produit[produit]) > TOLERANCE
            for produit, quantite, montant in zip(
                ventes["produit_id"], ventes["quantite"], ventes["montant"], strict=True
            )
        ],
        index=ventes.index,
        dtype=bool,
    )
    return split_on_motif(
        ventes,
        [
            (~ventes["client_id"].isin(list(client_ids)), "client_inconnu"),
            (~ventes["produit_id"].isin(list(prix_par_produit)), "produit_inconnu"),
            (ventes["date_vente"] > pd.Timestamp(today), "date_future"),  # today is accepted
            (montant_incoherent, "montant_incoherent"),
        ],
    )
