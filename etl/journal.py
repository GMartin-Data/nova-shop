"""The business journal etl_log.csv: one line per file and per step, written by this module only."""

from __future__ import annotations

import csv
import signal
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import FrameType
from typing import Literal, NoReturn

# The three statuses of the brief.
Statut = Literal["ok", "skip", "error"]

# The 12 columns of the brief, in this order.
COLUMNS = (
    "date_traitement",
    "pipeline",
    "etape",
    "fichier_entree",
    "cible",
    "heure_debut",
    "heure_fin",
    "duree_s",
    "lignes_traitees",
    "lignes_rejetees",
    "statut",
    "message",
)


@dataclass(frozen=True)
class JournalLine:
    """What one step did with one file.

    date_traitement is the now of the run, the same as in the oltp tables, so that the journal
    and the database can be joined. lignes_traitees counts the lines read, lignes_rejetees the
    rejected ones among them.
    """

    date_traitement: datetime
    pipeline: str
    etape: str
    fichier_entree: str
    cible: str
    heure_debut: datetime
    heure_fin: datetime
    lignes_traitees: int
    lignes_rejetees: int
    statut: Statut
    message: str


def _interrupt(signum: int, frame: FrameType | None) -> NoReturn:
    raise InterruptedError("arrêt demandé (SIGTERM), par exemple délai dépassé")


def journal_sigterm() -> None:
    """Turn SIGTERM into an exception, so that a stopped command writes its error line.

    Airflow stops a task that runs too long with SIGTERM, which by default ends Python at
    once: no transaction is left open, but nothing is journaled either.
    """
    signal.signal(signal.SIGTERM, _interrupt)


def bilan_message(valides: int, doublons: int, ecrites: int, inchangees: int) -> str:
    """Write the rest of the balance in the fixed format of the message column.

    Args:
        valides: Lines kept after duplicates and rejects.
        doublons: Duplicate lines dropped (not rejects).
        ecrites: Rows written in the database (inserted or updated).
        inchangees: Valid rows left untouched (unchanged, or already loaded).

    Returns:
        "valides : V ; doublons écartés : D ; écrites : W ; inchangées : U"
        (label : number pairs: no plural to agree, easy to split).
    """
    return (
        f"valides : {valides} ; doublons écartés : {doublons} ; "
        f"écrites : {ecrites} ; inchangées : {inchangees}"
    )


def journal_row(line: JournalLine) -> dict[str, str]:
    """Format a journal line as the text of the 12 columns.

    Args:
        line: The journal line.

    Returns:
        Column name -> text; date_traitement keeps its microseconds (joins with the database),
        heure_debut and heure_fin are to the second, duree_s to the millisecond.
    """
    duree = (line.heure_fin - line.heure_debut).total_seconds()
    return {
        "date_traitement": line.date_traitement.isoformat(sep=" "),  # microseconds kept
        "pipeline": line.pipeline,
        "etape": line.etape,
        "fichier_entree": line.fichier_entree,
        "cible": line.cible,
        "heure_debut": line.heure_debut.isoformat(sep=" ", timespec="seconds"),
        "heure_fin": line.heure_fin.isoformat(sep=" ", timespec="seconds"),
        "duree_s": f"{duree:.3f}",
        "lignes_traitees": str(line.lignes_traitees),
        "lignes_rejetees": str(line.lignes_rejetees),
        "statut": line.statut,
        "message": line.message,
    }


def append_journal(path: Path, line: JournalLine) -> None:
    """Append a line to the journal; write the header first if the file does not exist yet.

    Args:
        path: The journal file, for example data/etl_log.csv.
        line: The journal line.
    """
    new_file = not path.exists()
    # newline="": the csv module writes its own line endings (and quotes what needs it).
    with path.open("a", encoding="utf-8", newline="") as file:
        # Declared: otherwise the checker types the keys as the 12 literal names, not str.
        writer: csv.DictWriter[str] = csv.DictWriter(file, fieldnames=COLUMNS)
        if new_file:
            writer.writeheader()
        writer.writerow(journal_row(line))
