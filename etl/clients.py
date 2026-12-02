"""Business rules for clients.csv: pure functions on DataFrames, no database access."""

from __future__ import annotations

import pandas as pd

# Columns of clients.csv, in file order (the brief, section 2).
CSV_COLUMNS = (
    "client_id",
    "nom",
    "prenom",
    "email",
    "telephone",
    "adresse",
    "ville",
    "code_postal",
    "date_naissance",
    "updated_at",
)


def clean_clients(clients: pd.DataFrame) -> pd.DataFrame:
    """Normalise client text values; never rejects a row.

    Trims every value and turns empty ones into nulls (an empty telephone is a null, not a
    reject), lowercases the email, uppercases nom, capitalises each part of prenom, and
    collapses repeated inner spaces in nom and prenom.

    Args:
        clients: One row per CSV line, every value read as text.

    Returns:
        The same rows, cleaned; types are unchanged (code_postal stays text).
    """
    cleaned = clients.copy()
    for column in CSV_COLUMNS:
        values = cleaned[column].str.strip()
        cleaned[column] = values.mask(values == "")  # empty text becomes a null
    for column in ("nom", "prenom"):
        cleaned[column] = cleaned[column].str.replace(r"\s+", " ", regex=True)
    cleaned["nom"] = cleaned["nom"].str.upper()
    cleaned["prenom"] = cleaned["prenom"].str.title()  # Jean-Pierre, Marie Claire
    cleaned["email"] = cleaned["email"].str.lower()
    return cleaned


def deduplicate_clients(clients: pd.DataFrame) -> pd.DataFrame:
    """Keep one row per client_id: the one with the most recent updated_at.

    On equal updated_at, the row that comes last in the file (highest numero_ligne) wins.
    Dropped rows are not rejects: the caller counts them for the journal message.

    Args:
        clients: One row per CSV line, with client_id, a typed updated_at and numero_ligne.

    Returns:
        One row per client_id, all columns kept.
    """
    # Sort so that the winner of each client_id comes last, then keep that last row.
    ordered = clients.sort_values(["updated_at", "numero_ligne"])
    deduplicated = ordered.drop_duplicates(subset="client_id", keep="last")
    # Back to file order: easier to read, and to compare with the CSV.
    return deduplicated.sort_values("numero_ligne").reset_index(drop=True)
