"""One step per batch file: read it, apply its rules, write its rows and rejects, journal it."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
import psycopg

from etl.categories import (
    clean_categories,
    deduplicate_categories,
    type_categories,
    validate_categories,
)
from etl.clients import clean_clients, deduplicate_clients, type_clients, validate_clients
from etl.journal import JournalLine, Statut, append_journal, bilan_message
from etl.oltp import (
    CATEGORIE_COLUMNS,
    INSERT_VENTES,
    PRODUIT_COLUMNS,
    UPSERT_CATEGORIES,
    UPSERT_PRODUITS,
    current_prix,
    existing_categorie_ids,
    existing_client_ids,
    plain_rows,
    rejet_rows,
    sync_rejets,
    upsert_clients,
    vente_rows,
    write_rows,
)
from etl.produits import clean_produits, deduplicate_produits, type_produits, validate_produits
from etl.reading import read_batch_file
from etl.ventes import clean_ventes, deduplicate_ventes, type_ventes, validate_ventes

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Bilan:
    """What happened to the lines of one file."""

    lues: int
    doublons: int
    rejetees: int
    valides: int
    ecrites: int

    @property
    def inchangees(self) -> int:
        """Valid rows left untouched: unchanged, or already loaded."""
        return self.valides - self.ecrites


def record_rejects(
    conn: psycopg.Connection,
    raw: pd.DataFrame,
    rejects: list[pd.DataFrame],
    lot: str,
    fichier: str,
    now: datetime,
) -> int:
    """Replace the rejects of this batch file in oltp.rejets with those of every rule step.

    Args:
        conn: An open connection; the caller commits.
        raw: The lines as read from the file, for the raw text of each reject.
        rejects: The rejects of each rule step, with numero_ligne and motif.
        lot: The batch, for example "lot2".
        fichier: The file name, for example "clients.csv".
        now: The date_traitement of this run.

    Returns:
        The number of rejected lines.
    """
    every = pd.concat([frame[["numero_ligne", "motif"]] for frame in rejects])
    sync_rejets(conn, lot, fichier, rejet_rows(raw, every, lot, fichier, now))
    return len(every)


def load_categories(conn: psycopg.Connection, path: Path, lot: str, now: datetime) -> Bilan:
    """Load categories.csv into oltp.categories.

    Args:
        conn: An open connection, inside the transaction of the file.
        path: The categories.csv file of the batch.
        lot: The batch, for example "lot2".
        now: The date_traitement of this run.

    Returns:
        What happened to the lines of the file.
    """
    raw = read_batch_file(path)
    typed, type_rejects = type_categories(clean_categories(raw))
    deduplicated = deduplicate_categories(typed)
    valid, rejects = validate_categories(deduplicated)
    ecrites = write_rows(conn, UPSERT_CATEGORIES, plain_rows(valid, CATEGORIE_COLUMNS, now))
    rejetees = record_rejects(conn, raw, [type_rejects, rejects], lot, path.name, now)
    return Bilan(len(raw), len(typed) - len(deduplicated), rejetees, len(valid), ecrites)


def load_produits(conn: psycopg.Connection, path: Path, lot: str, now: datetime) -> Bilan:
    """Load produits.csv into oltp.produits, against the categories in the database.

    Args:
        conn: An open connection, inside the transaction of the file.
        path: The produits.csv file of the batch.
        lot: The batch, for example "lot2".
        now: The date_traitement of this run.

    Returns:
        What happened to the lines of the file.
    """
    raw = read_batch_file(path)
    typed, type_rejects = type_produits(clean_produits(raw))
    deduplicated = deduplicate_produits(typed)
    valid, rejects = validate_produits(deduplicated, existing_categorie_ids(conn))
    ecrites = write_rows(conn, UPSERT_PRODUITS, plain_rows(valid, PRODUIT_COLUMNS, now))
    rejetees = record_rejects(conn, raw, [type_rejects, rejects], lot, path.name, now)
    return Bilan(len(raw), len(typed) - len(deduplicated), rejetees, len(valid), ecrites)


def load_clients(conn: psycopg.Connection, path: Path, lot: str, now: datetime) -> Bilan:
    """Load clients.csv into oltp.clients.

    Args:
        conn: An open connection, inside the transaction of the file.
        path: The clients.csv file of the batch.
        lot: The batch, for example "lot2".
        now: The date_traitement of this run.

    Returns:
        What happened to the lines of the file.
    """
    raw = read_batch_file(path)
    typed, type_rejects = type_clients(clean_clients(raw))
    deduplicated = deduplicate_clients(typed)
    valid, rejects = validate_clients(deduplicated)
    ecrites = upsert_clients(conn, valid, now)
    rejetees = record_rejects(conn, raw, [type_rejects, rejects], lot, path.name, now)
    return Bilan(len(raw), len(typed) - len(deduplicated), rejetees, len(valid), ecrites)


def load_ventes(conn: psycopg.Connection, path: Path, lot: str, now: datetime) -> Bilan:
    """Load ventes.csv into oltp.ventes, against the clients and prices in the database.

    Args:
        conn: An open connection, inside the transaction of the file.
        path: The ventes.csv file of the batch.
        lot: The batch, for example "lot2".
        now: The date_traitement of this run; its day is the limit of date_future.

    Returns:
        What happened to the lines of the file.
    """
    raw = read_batch_file(path)
    typed, type_rejects = type_ventes(clean_ventes(raw))
    kept, duplicate_rejects = deduplicate_ventes(typed)
    valid, rejects = validate_ventes(
        kept, existing_client_ids(conn), current_prix(conn), now.date()
    )
    ecrites = write_rows(conn, INSERT_VENTES, vente_rows(valid, now))
    rejetees = record_rejects(
        conn, raw, [type_rejects, duplicate_rejects, rejects], lot, path.name, now
    )
    # Exact duplicates dropped; contradictory ones are rejects, counted in rejetees.
    doublons = len(typed) - len(kept) - len(duplicate_rejects)
    return Bilan(len(raw), doublons, rejetees, len(valid), ecrites)


@dataclass(frozen=True)
class Step:
    """One file of a batch: its step name (also the Airflow task_id), its table, its loader."""

    etape: str
    cible: str
    load: Callable[[psycopg.Connection, Path, str, datetime], Bilan]
    optional: bool = False  # an absent optional file is a skip, any other absent file an error


# In load order: products need the categories, sales need the clients and the prices.
STEPS = (
    Step("categories", "oltp.categories", load_categories),
    Step("produits", "oltp.produits", load_produits),
    Step("clients", "oltp.clients", load_clients),
    Step("ventes", "oltp.ventes", load_ventes, optional=True),  # absent from lot1
)


def run_step(
    step: Step, lot: str, data_dir: Path, journal: Path, pipeline: str, now: datetime
) -> None:
    """Run one step in its own transaction and write its journal line.

    On failure, the transaction is rolled back, an error line is journaled and the exception
    is raised again, so that the caller (and Airflow) see the failure.

    Args:
        step: The file to load.
        lot: The batch, for example "lot1".
        data_dir: The folder that holds the batches.
        journal: The journal file.
        pipeline: The pipeline name (the Airflow dag_id).
        now: The date_traitement of this run, the same for every step.
    """
    path = data_dir / lot / f"{step.etape}.csv"
    debut = datetime.now()

    def journal_line(statut: Statut, lues: int, rejetees: int, message: str) -> None:
        append_journal(
            journal,
            JournalLine(
                date_traitement=now,
                pipeline=pipeline,
                etape=step.etape,
                fichier_entree=str(path),
                cible=step.cible,
                heure_debut=debut,
                heure_fin=datetime.now(),
                lignes_traitees=lues,
                lignes_rejetees=rejetees,
                statut=statut,
                message=message,
            ),
        )

    if step.optional and not path.exists():
        journal_line("skip", 0, 0, f"fichier absent : {path}")
        logger.info("%s: skip, %s is absent", step.etape, path)
        return
    try:
        # autocommit connection + transaction block: one real transaction per file.
        with psycopg.connect(autocommit=True) as conn, conn.transaction():
            bilan = step.load(conn, path, lot, now)
    except Exception as exc:
        journal_line("error", 0, 0, f"échec : {type(exc).__name__} : {exc}")
        logger.error("%s: error, %s", step.etape, exc)
        raise
    message = bilan_message(bilan.valides, bilan.doublons, bilan.ecrites, bilan.inchangees)
    journal_line("ok", bilan.lues, bilan.rejetees, message)
    logger.info("%s: ok, read %d, %s", step.etape, bilan.lues, message)
