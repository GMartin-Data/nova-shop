"""The service indicators, computed from a synthetic journal and synthetic backup files."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import pandas as pd
import pytest
from sli import (
    Etat,
    Indicator,
    backup_age,
    failures,
    format_value,
    freshness,
    indicators,
    longest_run,
    read_journal,
    reject_rate,
    runs,
    success_rate,
)

from etl.journal import JournalLine, Statut, append_journal

NOW = datetime(2027, 1, 4, 14, 0)
NOON = datetime(2027, 1, 4, 12, 0)
ETL1 = ("categories", "clients", "produits", "ventes")


def write_step(
    path: Path,
    etape: str,
    debut: datetime,
    statuts: tuple[Statut, ...] = ("ok",),
    lues: int = 100,
    rejetees: int = 0,
    pipeline: str = "novashop_lot",
) -> None:
    """Journal one execution of a step, one line per status, 10 seconds long."""
    for statut in statuts:
        append_journal(
            path,
            JournalLine(
                date_traitement=debut,
                pipeline=pipeline,
                etape=etape,
                fichier_entree="source",
                cible=f"cible_{etape}",
                heure_debut=debut,
                heure_fin=debut + timedelta(seconds=10),
                lignes_traitees=lues,
                lignes_rejetees=rejetees,
                statut=statut,
                message="",
            ),
        )


def write_run(path: Path, debut: datetime, dbt: tuple[Statut, ...] = ("ok", "ok")) -> None:
    """Journal a whole run, a step per minute: 5 minutes and 10 seconds."""
    for minute, etape in enumerate((*ETL1, "el_oltp_to_olap")):
        write_step(path, etape, debut + timedelta(minutes=minute))
    write_step(path, "dbt_build", debut + timedelta(minutes=5), dbt)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "etl_log.csv"


# State of an indicator


@pytest.mark.parametrize(
    ("valeur", "sens", "etat"),
    [
        (10.0, "max", "tenu"),  # the target itself is met
        (10.1, "max", "pas tenu"),
        (10.0, "min", "tenu"),
        (9.9, "min", "pas tenu"),
        (None, "max", "pas de donnée"),  # never green without a measure
        (None, "min", "pas de donnée"),
    ],
)
def test_state_compares_the_value_with_the_target(
    valeur: float | None, sens: Literal["max", "min"], etat: Etat
) -> None:
    assert Indicator("x", valeur, 10.0, sens, "h", "").etat == etat


@pytest.mark.parametrize(
    ("valeur", "unite", "sens", "texte"),
    [
        (None, "h", "max", "—"),
        (3.5, "h", "max", "3 h 30"),
        (31 / 6, "min", "max", "5 min 10 s"),  # exact seconds: no extra one from the floats
        (92.857, "%", "min", "92,8 %"),
        (100.0, "%", "min", "100,0 %"),
        # Just beyond the target (95, 1, 26): the text must not say that it is met.
        (94.958, "%", "min", "94,9 %"),
        (1.04, "%", "max", "1,1 %"),
        (26.001, "h", "max", "26 h 01"),
    ],
)
def test_value_is_never_rounded_to_the_good_side(
    valeur: float | None,
    unite: Literal["h", "min", "%"],
    sens: Literal["max", "min"],
    texte: str,
) -> None:
    assert format_value(valeur, unite, sens) == texte


# Reading


def test_absent_journal_is_an_empty_one(path: Path) -> None:
    assert read_journal(path).empty


def test_only_the_airflow_pipeline_is_read(path: Path) -> None:
    write_step(path, "clients", NOON, pipeline="etl1")  # a run by hand, for development
    write_step(path, "clients", NOON)

    assert len(read_journal(path)) == 1


# Freshness


def test_freshness_is_the_age_of_the_last_successful_build(path: Path) -> None:
    write_run(path, NOON - timedelta(days=1))
    write_run(path, NOON)

    # The build ended at 12:05:10.
    assert freshness(read_journal(path), NOW) == pytest.approx(1.9139, abs=1e-3)


def test_failed_build_does_not_refresh(path: Path) -> None:
    write_run(path, NOON - timedelta(days=1))
    write_run(path, NOON, dbt=("ok", "error", "skip"))

    assert freshness(read_journal(path), NOW) == pytest.approx(25.9139, abs=1e-3)


def test_freshness_without_any_successful_build(path: Path) -> None:
    write_run(path, NOON, dbt=("error",))

    assert freshness(read_journal(path), NOW) is None


# Success rate


def test_a_step_counts_once_whatever_its_number_of_lines(path: Path) -> None:
    write_run(path, NOON, dbt=("ok", "ok", "ok", "error"))

    assert success_rate(read_journal(path), NOW) == pytest.approx(100 * 5 / 6)


def test_absent_sales_file_is_neither_a_success_nor_a_failure(path: Path) -> None:
    write_step(path, "clients", NOON)
    write_step(path, "produits", NOON, ("error",))
    write_step(path, "ventes", NOON, ("skip",))

    assert success_rate(read_journal(path), NOW) == pytest.approx(50)


def test_success_rate_forgets_what_is_older_than_7_days(path: Path) -> None:
    write_step(path, "clients", NOW - timedelta(days=7, minutes=1), ("error",))
    write_step(path, "clients", NOON)

    assert success_rate(read_journal(path), NOW) == 100


# Runs


def test_runs_are_separated_when_a_step_comes_back(path: Path) -> None:
    write_run(path, NOON - timedelta(days=1))
    write_run(path, NOON)

    result = runs(read_journal(path))

    assert list(result["debut"]) == [NOON - timedelta(days=1), NOON]
    assert list(result["duree_min"]) == pytest.approx([5 + 1 / 6] * 2)
    assert list(result["etat"]) == ["réussie", "réussie"]


def test_run_stopped_by_an_error_is_not_mixed_with_the_next(path: Path) -> None:
    write_step(path, "categories", NOON, ("error",))
    write_step(path, "clients", NOON + timedelta(minutes=1))
    write_run(path, NOON + timedelta(minutes=30))

    assert list(runs(read_journal(path))["etat"]) == ["en échec", "réussie"]


def test_failed_choice_of_the_batch_is_a_run_of_its_own(path: Path) -> None:
    write_step(path, "choisir_lot", NOON, ("error",))
    write_run(path, NOON + timedelta(minutes=30))

    result = runs(read_journal(path))

    assert list(result["etat"]) == ["en échec", "réussie"]
    assert list(result["duree_min"])[1] == pytest.approx(5 + 1 / 6)


def test_run_without_all_its_steps_is_incomplete(path: Path) -> None:
    write_step(path, "categories", NOON)
    write_step(path, "clients", NOON + timedelta(minutes=1))

    assert list(runs(read_journal(path))["etat"]) == ["incomplète"]


def test_longest_run_ignores_failed_runs_and_old_ones(path: Path) -> None:
    write_run(path, NOW - timedelta(days=8))
    write_step(path, "categories", NOON - timedelta(hours=5), ("error",))
    write_step(path, "clients", NOON - timedelta(hours=1))
    assert longest_run(runs(read_journal(path)), NOW) is None

    write_run(path, NOON)
    assert longest_run(runs(read_journal(path)), NOW) == pytest.approx(5 + 1 / 6)


# Rejects


def test_reject_rate_reads_the_last_successful_load_of_each_file(path: Path) -> None:
    write_step(path, "clients", NOON - timedelta(days=1), lues=100, rejetees=50)
    write_step(path, "clients", NOON, lues=100, rejetees=2)
    write_step(path, "ventes", NOON, lues=300, rejetees=2)
    write_step(path, "clients", NOON + timedelta(hours=1), ("error",), lues=0)
    write_step(path, "dbt_build", NOON, lues=9999)  # reads tables, rejects nothing

    assert reject_rate(read_journal(path)) == pytest.approx(1.0)


def test_reject_rate_without_any_line_read(path: Path) -> None:
    write_step(path, "ventes", NOON, ("skip",), lues=0)

    assert reject_rate(read_journal(path)) is None


# Backups


def test_backup_age_reads_the_newest_complete_file_of_its_kind(tmp_path: Path) -> None:
    for name in (
        "novashop_olap_full_20270103T123501.dump",
        "novashop_olap_full_20270104T120000.dump",
        "novashop_olap_full_20270104T133000.dump.partial",  # not finished
        "novashop_olap_snapshots_20270104T130000.dump",
        "novashop_olap_full_20270104T120000_copie.dump",  # copied by hand
        "notes.txt",
    ):
        (tmp_path / name).touch()

    assert backup_age(tmp_path, "full", NOW) == pytest.approx(2)
    assert backup_age(tmp_path, "snapshots", NOW) == pytest.approx(1)


def test_backup_age_without_backup(tmp_path: Path) -> None:
    assert backup_age(tmp_path / "absent", "full", NOW) is None


# Failures and the whole set


def test_failures_name_the_step_and_never_the_message(path: Path) -> None:
    write_step(path, "clients", NOON, ("error",))
    write_step(path, "ventes", NOON)

    result = failures(read_journal(path), NOW)

    assert list(result["etape"]) == ["clients"]
    assert "message" not in result.columns  # an error text can quote personal data


def test_the_six_indicators_and_their_targets(path: Path, tmp_path: Path) -> None:
    write_run(path, NOON)

    result = indicators(read_journal(path), tmp_path, NOW)

    assert [(i.cible, i.sens, i.unite) for i in result] == [
        (26, "max", "h"),
        (95, "min", "%"),
        (10, "max", "min"),
        (1, "max", "%"),
        (5, "max", "h"),
        (25, "max", "h"),
    ]
    assert [i.etat for i in result] == ["tenu"] * 4 + ["pas de donnée"] * 2


def test_no_data_at_all_gives_no_green_indicator(path: Path, tmp_path: Path) -> None:
    journal = read_journal(path)

    assert isinstance(journal, pd.DataFrame)
    assert {i.etat for i in indicators(journal, tmp_path, NOW)} == {"pas de donnée"}
    assert runs(journal).empty
    assert failures(journal, NOW).empty
