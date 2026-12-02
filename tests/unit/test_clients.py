"""Client rules, on synthetic rows only (never copied from the real batches)."""

from __future__ import annotations

import pandas as pd

from etl.clients import deduplicate_clients


def make_clients(*rows: tuple[int, int, str, str]) -> pd.DataFrame:
    """Build a typed clients frame from (numero_ligne, client_id, ville, updated_at) tuples."""
    return pd.DataFrame(
        {
            "numero_ligne": [row[0] for row in rows],
            "client_id": [row[1] for row in rows],
            "ville": [row[2] for row in rows],
            "updated_at": [pd.Timestamp(row[3]) for row in rows],
        }
    )


def test_exact_duplicate_is_kept_once() -> None:
    clients = make_clients(
        (2, 1, "Lyon", "2024-01-10 08:00:00"),
        (3, 1, "Lyon", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert result["client_id"].tolist() == [1]


def test_most_recent_updated_at_wins() -> None:
    clients = make_clients(
        (2, 1, "Paris", "2024-03-01 09:00:00"),
        (3, 1, "Lyon", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert result["ville"].tolist() == ["Paris"]


def test_equal_updated_at_keeps_last_line_of_file() -> None:
    clients = make_clients(
        (2, 1, "Lyon", "2024-01-10 08:00:00"),
        (3, 1, "Nice", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert result["ville"].tolist() == ["Nice"]
    assert result["numero_ligne"].tolist() == [3]


def test_distinct_clients_are_untouched() -> None:
    clients = make_clients(
        (2, 1, "Lyon", "2024-01-10 08:00:00"),
        (3, 2, "Nice", "2024-01-10 08:00:00"),
    )

    result = deduplicate_clients(clients)

    assert sorted(result["client_id"].tolist()) == [1, 2]
