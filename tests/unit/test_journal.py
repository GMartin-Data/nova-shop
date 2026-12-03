"""The journal etl_log.csv, written in a temporary directory."""

from __future__ import annotations

import csv
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from etl.journal import COLUMNS, JournalLine, append_journal, bilan_message, journal_row

LINE = JournalLine(
    date_traitement=datetime(2026, 12, 3, 15, 7, 50, 933926),
    pipeline="etl1",
    etape="clients",
    fichier_entree="data/lot2/clients.csv",
    cible="oltp.clients",
    heure_debut=datetime(2026, 12, 3, 15, 7, 50, 933926),
    heure_fin=datetime(2026, 12, 3, 15, 7, 51, 183926),  # 0.25 s later
    lignes_traitees=553,
    lignes_rejetees=0,
    statut="ok",
    message="valides : 550 ; doublons écartés : 3 ; écrites : 95 ; inchangées : 455",
)


def read_journal(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read the journal back: its header and its rows."""
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        return list(reader.fieldnames or []), list(reader)


def test_bilan_message_has_the_fixed_format() -> None:
    message = bilan_message(valides=550, doublons=3, ecrites=95, inchangees=455)

    assert message == "valides : 550 ; doublons écartés : 3 ; écrites : 95 ; inchangées : 455"


def test_journal_has_the_12_columns_of_the_brief() -> None:
    assert len(COLUMNS) == 12
    assert list(journal_row(LINE)) == list(COLUMNS)


def test_row_formats_times_counts_and_duration() -> None:
    row = journal_row(LINE)

    assert row["date_traitement"] == "2026-12-03 15:07:50.933926"  # same value as in oltp
    assert row["heure_debut"] == "2026-12-03 15:07:50"
    assert row["heure_fin"] == "2026-12-03 15:07:51"
    assert row["duree_s"] == "0.250"
    assert (row["lignes_traitees"], row["lignes_rejetees"]) == ("553", "0")
    assert row["statut"] == "ok"


def test_first_append_writes_the_header_then_the_line(tmp_path: Path) -> None:
    path = tmp_path / "etl_log.csv"

    append_journal(path, LINE)

    header, rows = read_journal(path)
    assert header == list(COLUMNS)
    assert rows == [journal_row(LINE)]


def test_next_appends_add_lines_without_a_second_header(tmp_path: Path) -> None:
    path = tmp_path / "etl_log.csv"
    skipped = replace(LINE, etape="ventes", lignes_traitees=0, statut="skip", message="absent")

    append_journal(path, LINE)
    append_journal(path, skipped)

    _, rows = read_journal(path)
    assert [row["etape"] for row in rows] == ["clients", "ventes"]
    assert path.read_text(encoding="utf-8").count("date_traitement") == 1


def test_message_with_comma_and_accents_survives_the_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "etl_log.csv"
    # An error message can hold the separator of the file: the csv module must quote it.
    message = "échec : colonne absente, fichier data/lot2/clients.csv"

    append_journal(path, replace(LINE, statut="error", message=message))

    _, (row,) = read_journal(path)
    assert row["message"] == message
