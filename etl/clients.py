"""Business rules for clients.csv: pure functions on DataFrames, no database access."""

from __future__ import annotations

import pandas as pd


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
