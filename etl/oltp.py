"""Writes to the OLTP database: SQL statements, and rows converted to plain Python values."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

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


# A rejected line is kept once per batch and file: replaying a batch adds no duplicate.
INSERT_REJETS = """
insert into oltp.rejets (lot, fichier, numero_ligne, donnees, motif, date_traitement)
values (%s, %s, %s, %s, %s, %s)
on conflict (lot, fichier, numero_ligne) do nothing
"""


def rejet_rows(
    raw: pd.DataFrame, rejects: pd.DataFrame, lot: str, fichier: str, now: datetime
) -> list[tuple[object, ...]]:
    """Build one oltp.rejets row per rejected line, with the raw text of the line.

    Args:
        raw: The lines as read from the file (text values and numero_ligne).
        rejects: The rejected lines of every step, with numero_ligne and motif.
        lot: The batch, for example "lot2".
        fichier: The file name, for example "clients.csv".
        now: The date_traitement of this run.

    Returns:
        (lot, fichier, numero_ligne, donnees, motif, date_traitement) tuples in file order;
        donnees maps each column of the file to its raw text.
    """
    lines = raw.set_index("numero_ligne")  # look up the raw text of a line by its number
    ordered = rejects.sort_values("numero_ligne")
    return [
        (lot, fichier, int(numero_ligne), lines.loc[numero_ligne].to_dict(), motif, now)
        for numero_ligne, motif in zip(ordered["numero_ligne"], ordered["motif"], strict=True)
    ]


def insert_rejets(conn: psycopg.Connection, rows: list[tuple[object, ...]]) -> int:
    """Insert reject rows; a line already rejected for this batch and file is skipped.

    Args:
        conn: An open connection; the caller commits.
        rows: Rows built by rejet_rows.

    Returns:
        The number of rejects inserted.
    """
    with conn.cursor() as cursor:
        # Jsonb: psycopg sends the dict as a jsonb value.
        cursor.executemany(INSERT_REJETS, [(*row[:3], Jsonb(row[3]), *row[4:]) for row in rows])
        return cursor.rowcount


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
