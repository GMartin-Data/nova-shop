"""Writes to the OLTP database: SQL statements, and rows converted to plain Python values."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import LiteralString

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
# The updated_at condition never lets an older version overwrite a newer one: replaying an
# older batch writes nothing. On an equal updated_at with other values, the file wins.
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
and excluded.updated_at >= existing.updated_at
"""


# oltp.rejets holds, for a batch and file, the rejects of its last run. Same guard as the
# other tables: a line rejected again with the same text and motif keeps its date_traitement.
UPSERT_REJETS = """
insert into oltp.rejets as existing (
    lot, fichier, numero_ligne, donnees, motif, date_traitement
)
values (%s, %s, %s, %s, %s, %s)
on conflict (lot, fichier, numero_ligne) do update set
    donnees = excluded.donnees,
    motif = excluded.motif,
    date_traitement = excluded.date_traitement
where (existing.donnees, existing.motif) is distinct from (excluded.donnees, excluded.motif)
"""

# Lines of this batch and file no longer rejected by this run. The cast types an empty list;
# "<> all" of an empty array is true, so a run without rejects deletes them all.
DELETE_OBSOLETE_REJETS = """
delete from oltp.rejets
where lot = %s and fichier = %s and numero_ligne <> all(%s::integer[])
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


def sync_rejets(
    conn: psycopg.Connection, lot: str, fichier: str, rows: list[tuple[object, ...]]
) -> None:
    """Make oltp.rejets hold the rejects of this run for one batch file.

    A line no longer rejected is deleted; a line rejected with another motif is updated; a
    line rejected again unchanged keeps its date_traitement.

    Args:
        conn: An open connection; the caller commits.
        lot: The batch, for example "lot2".
        fichier: The file name, for example "ventes.csv".
        rows: Rows built by rejet_rows for this batch and file; empty when nothing is rejected.
    """
    with conn.cursor() as cursor:
        numeros = [row[2] for row in rows]
        cursor.execute(DELETE_OBSOLETE_REJETS, (lot, fichier, numeros))
        # Jsonb: psycopg sends the dict as a jsonb value.
        cursor.executemany(UPSERT_REJETS, [(*row[:3], Jsonb(row[3]), *row[4:]) for row in rows])


def client_rows(clients: pd.DataFrame, now: datetime) -> list[tuple[object, ...]]:
    """Convert valid clients to rows of plain Python values, in the order of UPSERT_CLIENTS.

    Args:
        clients: Typed, deduplicated, valid clients.
        now: The date_traitement of this run, added at the end of every row.

    Returns:
        One tuple per client: int, str, date, datetime or None (never a pandas value).
    """
    # A date, not a midnight timestamp; plain_rows does the rest.
    dated = clients.assign(date_naissance=clients["date_naissance"].dt.date)
    return plain_rows(dated, CLIENT_COLUMNS, now)


def upsert_clients(conn: psycopg.Connection, clients: pd.DataFrame, now: datetime) -> int:
    """Insert new clients and update changed ones; leave unchanged ones untouched.

    Args:
        conn: An open connection; the caller commits.
        clients: Typed, deduplicated, valid clients.
        now: The date_traitement of this run.

    Returns:
        The number of clients written (inserted or updated); unchanged ones are not counted.
    """
    return write_rows(conn, UPSERT_CLIENTS, client_rows(clients, now))


# Columns of oltp.categories and oltp.produits filled from the files, in statement order.
CATEGORIE_COLUMNS = ("categorie_id", "libelle", "updated_at")
PRODUIT_COLUMNS = ("produit_id", "libelle", "categorie_id", "prix", "updated_at")

# Same guard as for clients: an unchanged row keeps its date_traitement, an older version
# never overwrites a newer one.
UPSERT_CATEGORIES = """
insert into oltp.categories as existing (categorie_id, libelle, updated_at, date_traitement)
values (%s, %s, %s, %s)
on conflict (categorie_id) do update set
    libelle = excluded.libelle,
    updated_at = excluded.updated_at,
    date_traitement = excluded.date_traitement
where (existing.libelle, existing.updated_at)
    is distinct from (excluded.libelle, excluded.updated_at)
    and excluded.updated_at >= existing.updated_at
"""

UPSERT_PRODUITS = """
insert into oltp.produits as existing (
    produit_id, libelle, categorie_id, prix, updated_at, date_traitement
)
values (%s, %s, %s, %s, %s, %s)
on conflict (produit_id) do update set
    libelle = excluded.libelle,
    categorie_id = excluded.categorie_id,
    prix = excluded.prix,
    updated_at = excluded.updated_at,
    date_traitement = excluded.date_traitement
where (existing.libelle, existing.categorie_id, existing.prix, existing.updated_at)
    is distinct from (excluded.libelle, excluded.categorie_id, excluded.prix, excluded.updated_at)
    and excluded.updated_at >= existing.updated_at
"""


def plain_rows(
    frame: pd.DataFrame, columns: Sequence[str], now: datetime
) -> list[tuple[object, ...]]:
    """Convert rows to plain Python values for psycopg, with now added at the end of each row.

    Args:
        frame: Typed rows.
        columns: The columns to send, in the order of the statement.
        now: The date_traitement of this run.

    Returns:
        One tuple per row: int, str, Decimal, date, datetime or None (never a pandas value).
    """
    selected = frame.loc[:, list(columns)]
    timestamps = selected.select_dtypes("datetime").columns
    # datetime, not pandas Timestamp
    selected = selected.assign(**{name: selected[name].dt.to_pydatetime() for name in timestamps})
    # object: numpy integers become int; then NaN and NaT become None, which psycopg sends as NULL.
    plain = selected.astype(object).where(selected.notna(), None)
    return [(*values, now) for values in plain.itertuples(index=False)]


def write_rows(
    conn: psycopg.Connection, statement: LiteralString, rows: list[tuple[object, ...]]
) -> int:
    """Run an insert or upsert statement once per row.

    Args:
        conn: An open connection; the caller commits.
        statement: The SQL statement, with one placeholder per value; a LiteralString
            (written in the code, never built from data), as psycopg requires.
        rows: Rows of plain Python values.

    Returns:
        The number of rows written; rows skipped by a guard or a conflict are not counted.
    """
    with conn.cursor() as cursor:
        cursor.executemany(statement, rows)
        return cursor.rowcount


def existing_categorie_ids(conn: psycopg.Connection) -> set[int]:
    """Read the categories present in the database, for the categorie_inconnue check.

    Args:
        conn: An open connection, after the categories of the batch are written.

    Returns:
        The categorie_id values of oltp.categories.
    """
    return {row[0] for row in conn.execute("select categorie_id from oltp.categories")}


# Columns of oltp.ventes filled from the file, in the order of INSERT_VENTES.
VENTE_COLUMNS = ("vente_id", "date_vente", "client_id", "produit_id", "quantite", "montant")

# A sale is never modified: no update, no guard. Replaying a batch inserts nothing.
INSERT_VENTES = """
insert into oltp.ventes (
    vente_id, date_vente, client_id, produit_id, quantite, montant, date_traitement
)
values (%s, %s, %s, %s, %s, %s, %s)
on conflict (vente_id) do nothing
"""


def vente_rows(ventes: pd.DataFrame, now: datetime) -> list[tuple[object, ...]]:
    """Convert valid sales to rows of plain Python values, in the order of INSERT_VENTES.

    Args:
        ventes: Typed, deduplicated, valid sales.
        now: The date_traitement of this run.

    Returns:
        One tuple per sale; date_vente is a date, montant a Decimal.
    """
    # A date, not a midnight timestamp; plain_rows does the rest.
    dated = ventes.assign(date_vente=ventes["date_vente"].dt.date)
    return plain_rows(dated, VENTE_COLUMNS, now)


def existing_client_ids(conn: psycopg.Connection) -> set[int]:
    """Read the clients present in the database, for the client_inconnu check.

    Args:
        conn: An open connection, after the clients of the batch are written.

    Returns:
        The client_id values of oltp.clients.
    """
    return {row[0] for row in conn.execute("select client_id from oltp.clients")}


def current_prix(conn: psycopg.Connection) -> dict[int, Decimal]:
    """Read the current price of every product, for the produit_inconnu and montant checks.

    Args:
        conn: An open connection, after the products of the batch are written.

    Returns:
        produit_id -> prix (psycopg reads numeric as Decimal).
    """
    return {row[0]: row[1] for row in conn.execute("select produit_id, prix from oltp.produits")}
