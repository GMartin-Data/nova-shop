"""Writes to the OLTP database: SQL statements, and rows converted to plain Python values."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import psycopg

# Columns of oltp.clients filled from the file, in the order of UPSERT_CLIENTS.
CLIENT_COLUMNS = (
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

# The guard (where ... is distinct from ...) skips unchanged clients: their date_traitement
# keeps the date of their last real change. date_traitement itself is never compared.
UPSERT_CLIENTS = """
insert into oltp.clients as existing (
    client_id, nom, prenom, email, telephone, adresse, ville, code_postal,
    date_naissance, updated_at, date_traitement
)
values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
on conflict (client_id) do update set
    nom = excluded.nom,
    prenom = excluded.prenom,
    email = excluded.email,
    telephone = excluded.telephone,
    adresse = excluded.adresse,
    ville = excluded.ville,
    code_postal = excluded.code_postal,
    date_naissance = excluded.date_naissance,
    updated_at = excluded.updated_at,
    date_traitement = excluded.date_traitement
where (
    existing.nom, existing.prenom, existing.email, existing.telephone, existing.adresse,
    existing.ville, existing.code_postal, existing.date_naissance, existing.updated_at
) is distinct from (
    excluded.nom, excluded.prenom, excluded.email, excluded.telephone, excluded.adresse,
    excluded.ville, excluded.code_postal, excluded.date_naissance, excluded.updated_at
)
"""


def client_rows(clients: pd.DataFrame, now: datetime) -> list[tuple[object, ...]]:
    """Convert valid clients to rows of plain Python values, in the order of UPSERT_CLIENTS.

    Args:
        clients: Typed, deduplicated, valid clients.
        now: The date_traitement of this run, added at the end of every row.

    Returns:
        One tuple per client: int, str, date, datetime or None (never a pandas value).
    """
    frame = clients.loc[:, list(CLIENT_COLUMNS)].assign(
        date_naissance=clients["date_naissance"].dt.date,  # a date, not a midnight timestamp
        updated_at=clients["updated_at"].dt.to_pydatetime(),  # datetime, not pandas Timestamp
    )
    # object: numpy integers become int; then NaN and NaT become None, which psycopg sends as NULL.
    plain = frame.astype(object).where(frame.notna(), None)
    return [(*values, now) for values in plain.itertuples(index=False)]


def upsert_clients(conn: psycopg.Connection, clients: pd.DataFrame, now: datetime) -> int:
    """Insert new clients and update changed ones; leave unchanged ones untouched.

    Args:
        conn: An open connection; the caller commits.
        clients: Typed, deduplicated, valid clients.
        now: The date_traitement of this run.

    Returns:
        The number of clients written (inserted or updated); unchanged ones are not counted.
    """
    with conn.cursor() as cursor:
        cursor.executemany(UPSERT_CLIENTS, client_rows(clients, now))
        return cursor.rowcount
