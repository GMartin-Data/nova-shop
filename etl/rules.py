"""Building blocks shared by the rules of every file: pure functions on DataFrames."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import Decimal

import pandas as pd

# An amount of money: 0, 1 or 2 decimals with a dot (49, 49.9, 49.90); numeric(10, 2) would
# round a third decimal, so a third one is rejected rather than rounded.
MONEY_PATTERN = r"[0-9]+(\.[0-9]{1,2})?"

# A check: a boolean Series (True means "reject this row") and the motif to record.
Check = tuple[pd.Series, str]


def strip_to_null(frame: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    """Trim the text of the given columns; an empty value becomes a null.

    Args:
        frame: Rows with text values.
        columns: The columns to clean; the others are left untouched.

    Returns:
        A cleaned copy of the frame.
    """
    cleaned = frame.copy()
    for column in columns:
        values = cleaned[column].str.strip()
        cleaned[column] = values.mask(values == "")  # empty text becomes a null
    return cleaned


def is_integer_text(values: pd.Series) -> pd.Series:
    """Tell which values are made of digits only (a null is not).

    Args:
        values: Text values.

    Returns:
        A boolean Series: True where the text is a non-negative integer.
    """
    return values.str.fullmatch(r"[0-9]+")


def is_money_text(values: pd.Series) -> pd.Series:
    """Tell which values are non-negative amounts with at most 2 decimals (a null is not).

    Args:
        values: Text values.

    Returns:
        A boolean Series: True where the text matches MONEY_PATTERN.
    """
    return values.str.fullmatch(MONEY_PATTERN)


def to_decimal(values: pd.Series) -> pd.Series:
    """Convert amounts checked by is_money_text to exact Decimal values, never floats.

    Args:
        values: Text values that all match MONEY_PATTERN.

    Returns:
        An object Series of Decimal.
    """
    return values.map(Decimal).astype(object)


def parse_timestamp(values: pd.Series) -> pd.Series:
    """Convert ISO timestamps (2024-01-10 08:00:00); anything else becomes NaT.

    Args:
        values: Text values.

    Returns:
        A datetime Series; NaT where the text is null or not an ISO timestamp.
    """
    return pd.to_datetime(values, format="%Y-%m-%d %H:%M:%S", errors="coerce")


def parse_date(values: pd.Series) -> pd.Series:
    """Convert ISO dates (1990-05-01); anything else becomes NaT.

    Args:
        values: Text values.

    Returns:
        A datetime Series at midnight; NaT where the text is null or not an ISO date.
    """
    return pd.to_datetime(values, format="%Y-%m-%d", errors="coerce")


def split_on_motif(
    frame: pd.DataFrame, checks: Sequence[Check]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split rows into kept and rejected ones; a rejected row gets the motif of its first fault.

    Args:
        frame: The rows to check.
        checks: (condition, motif) pairs, in the order of the checks; a condition is True
            for the rows to reject.

    Returns:
        (kept, rejects): kept rows, and rejected rows with a motif column.
    """
    # case_when keeps the first true condition: the order of the checks decides the motif.
    motif = pd.Series(None, index=frame.index, dtype="object").case_when(list(checks))
    rejected = motif.notna()
    rejects = frame[rejected].assign(motif=motif[rejected])
    return frame[~rejected].reset_index(drop=True), rejects.reset_index(drop=True)


def deduplicate(frame: pd.DataFrame, key: str) -> pd.DataFrame:
    """Keep one row per key: the one with the most recent updated_at.

    On equal updated_at, the row that comes last in the file (highest numero_ligne) wins.
    Dropped rows are not rejects: the caller counts them for the journal message.

    Args:
        frame: Rows with the key, a typed updated_at and numero_ligne.
        key: The identifier column, for example "client_id".

    Returns:
        One row per key, in file order, all columns kept.
    """
    # Sort so that the winner of each key comes last, then keep that last row.
    ordered = frame.sort_values(["updated_at", "numero_ligne"])
    deduplicated = ordered.drop_duplicates(subset=key, keep="last")
    # Back to file order: easier to read, and to compare with the CSV.
    return deduplicated.sort_values("numero_ligne").reset_index(drop=True)
