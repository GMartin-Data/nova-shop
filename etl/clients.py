"""Business rules for clients.csv: pure functions on DataFrames, no database access."""

from __future__ import annotations

import pandas as pd

from etl.rules import (
    deduplicate,
    is_integer_text,
    parse_date,
    parse_timestamp,
    split_on_motif,
    strip_to_null,
)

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

# A format check only: it cannot prove that the address exists.
EMAIL_PATTERN = r"[^@\s]+@[^@\s]+\.[^@\s]+"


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
    cleaned = strip_to_null(clients, CSV_COLUMNS)
    for column in ("nom", "prenom"):
        cleaned[column] = cleaned[column].str.replace(r"\s+", " ", regex=True)
    cleaned["nom"] = cleaned["nom"].str.upper()
    cleaned["prenom"] = cleaned["prenom"].str.title()  # Jean-Pierre, Marie Claire
    cleaned["email"] = cleaned["email"].str.lower()
    return cleaned


def type_clients(clients: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Type client_id, updated_at and date_naissance; reject the lines that do not convert.

    Dates must be in ISO format (no guessing between day and month). client_id and updated_at
    are required; an empty date_naissance stays null. A line with several faults gets only the
    first motif, in the order client_id, updated_at, date_naissance.

    Args:
        clients: Cleaned rows (text values, nulls for empty ones), with numero_ligne.

    Returns:
        (typed, rejects): typed rows, and rejected rows with their text values and a motif.
    """
    date_naissance = parse_date(clients["date_naissance"])
    kept, rejects = split_on_motif(
        clients,
        [
            (~is_integer_text(clients["client_id"]), "client_id_invalide"),
            (parse_timestamp(clients["updated_at"]).isna(), "updated_at_invalide"),
            (date_naissance.isna() & clients["date_naissance"].notna(), "date_naissance_invalide"),
        ],
    )
    typed = kept.assign(
        client_id=kept["client_id"].astype("int64"),
        updated_at=parse_timestamp(kept["updated_at"]),
        date_naissance=parse_date(kept["date_naissance"]),
    )
    return typed, rejects


def validate_clients(clients: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reject clients with a missing nom or prenom, an invalid email or an invalid code_postal.

    An empty code_postal stays null. A line with several faults gets only the first motif, in
    the order nom, prenom, email, code_postal.

    Args:
        clients: Typed, deduplicated rows, with numero_ligne.

    Returns:
        (valid, rejects): valid rows, and rejected rows with a motif.
    """
    # No space, a single @, a dot in the domain; accents allowed. A null never matches.
    email_ok = clients["email"].str.fullmatch(EMAIL_PATTERN)
    code_postal_ok = clients["code_postal"].str.fullmatch(r"[0-9]{5}")
    return split_on_motif(
        clients,
        [
            (clients["nom"].isna(), "nom_manquant"),
            (clients["prenom"].isna(), "prenom_manquant"),
            (~email_ok, "email_invalide"),
            (clients["code_postal"].notna() & ~code_postal_ok, "code_postal_invalide"),
        ],
    )


def deduplicate_clients(clients: pd.DataFrame) -> pd.DataFrame:
    """Keep one row per client_id: the most recent updated_at, then the last line of the file.

    Args:
        clients: One row per CSV line, with client_id, a typed updated_at and numero_ligne.

    Returns:
        One row per client_id, in file order, all columns kept.
    """
    return deduplicate(clients, "client_id")
