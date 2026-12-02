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
    updated_at = pd.to_datetime(
        clients["updated_at"], format="%Y-%m-%d %H:%M:%S", errors="coerce"
    )  # anything else becomes NaT
    date_naissance = pd.to_datetime(clients["date_naissance"], format="%Y-%m-%d", errors="coerce")

    # case_when keeps the first true condition: the order below is the order of the checks.
    motif = pd.Series(None, index=clients.index, dtype="object").case_when(
        [
            (~clients["client_id"].str.fullmatch(r"[0-9]+"), "client_id_invalide"),
            (updated_at.isna(), "updated_at_invalide"),
            (date_naissance.isna() & clients["date_naissance"].notna(), "date_naissance_invalide"),
        ]
    )
    rejected = motif.notna()

    typed = clients[~rejected].assign(
        client_id=clients["client_id"][~rejected].astype("int64"),
        updated_at=updated_at[~rejected],
        date_naissance=date_naissance[~rejected],
    )
    rejects = clients[rejected].assign(motif=motif[rejected])
    return typed.reset_index(drop=True), rejects.reset_index(drop=True)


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

    # case_when keeps the first true condition: the order below is the order of the checks.
    motif = pd.Series(None, index=clients.index, dtype="object").case_when(
        [
            (clients["nom"].isna(), "nom_manquant"),
            (clients["prenom"].isna(), "prenom_manquant"),
            (~email_ok, "email_invalide"),
            (clients["code_postal"].notna() & ~code_postal_ok, "code_postal_invalide"),
        ]
    )
    rejected = motif.notna()

    rejects = clients[rejected].assign(motif=motif[rejected])
    return clients[~rejected].reset_index(drop=True), rejects.reset_index(drop=True)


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
