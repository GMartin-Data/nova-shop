"""The service indicators (SLI) and their targets (SLO), from the journal and the backup files.

No database access: etl_log.csv and the names of the backup files hold everything measured
here. Definitions, targets and limits are explained in docs/sla.md. Every time is local
(Europe/Paris) and naive, like those of the journal.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import pandas as pd

TIME_COLUMNS = ["date_traitement", "heure_debut", "heure_fin"]
PIPELINE = "novashop_lot"
FILE_STEPS = ("categories", "clients", "produits", "ventes")
BUILD_STEP = "dbt_build"
# A run is complete when each of these left at least one line.
RUN_STEPS = frozenset((*FILE_STEPS, "el_oltp_to_olap", BUILD_STEP))
# Journaled only when it fails, always first: the rest of the run does not start.
CHOICE_STEP = "choisir_lot"
WINDOW = timedelta(days=7)

Etat = Literal["tenu", "pas tenu", "pas de donnée"]


@dataclass(frozen=True)
class Indicator:
    """A measure and its target; sens says whether the target is a maximum or a minimum."""

    nom: str
    valeur: float | None
    cible: float
    sens: Literal["max", "min"]
    unite: Literal["h", "min", "%"]
    aide: str

    @property
    def etat(self) -> Etat:
        """Whether the target is met; without a measure, neither met nor missed."""
        if self.valeur is None:
            return "pas de donnée"
        met = self.valeur <= self.cible if self.sens == "max" else self.valeur >= self.cible
        return "tenu" if met else "pas tenu"


def format_value(
    value: float | None, unite: Literal["h", "min", "%"], sens: Literal["max", "min"] = "max"
) -> str:
    """Write a measure in French: 3 h 05, 1 min 07 s, 98,5 %.

    Rounded away from the target, so that a value just beyond it is not shown as equal to it.

    Args:
        value: The measure, None if there is none.
        unite: Its unit.
        sens: Whether its target is a maximum (rounded up) or a minimum (rounded down).

    Returns:
        The text to display.
    """
    if value is None:
        return "—"
    scaled = round(value * (10 if unite == "%" else 60), 6)  # 6: drops the noise of the floats
    whole = math.ceil(scaled) if sens == "max" else math.floor(scaled)
    if unite == "%":
        return f"{whole / 10:.1f} %".replace(".", ",")
    if unite == "h":
        return f"{whole // 60} h {whole % 60:02d}"
    return f"{whole // 60} min {whole % 60:02d} s"


def read_journal(path: Path) -> pd.DataFrame:
    """Read the lines written by Airflow; those of runs by hand (development) are left out.

    Args:
        path: The journal, for example data/etl_log.csv.

    Returns:
        The lines in writing order, without the message, which can quote a data line.
    """
    columns = [
        *TIME_COLUMNS,
        "pipeline",
        "etape",
        "cible",
        "lignes_traitees",
        "lignes_rejetees",
        "statut",
    ]
    if path.exists():
        journal = pd.read_csv(path, usecols=columns)
    else:
        journal = pd.DataFrame(columns=columns)
    for column in TIME_COLUMNS:
        # ISO8601: date_traitement has no decimals when its microseconds are 0.
        journal[column] = pd.to_datetime(journal[column], format="ISO8601")
    return journal[journal["pipeline"] == PIPELINE].reset_index(drop=True)


def _hours(delta: timedelta) -> float:
    return delta.total_seconds() / 3600


def _recent(frame: pd.DataFrame, column: str, now: datetime) -> pd.DataFrame:
    return frame[frame[column] >= now - WINDOW]


def freshness(journal: pd.DataFrame, now: datetime) -> float | None:
    """Return the hours since the end of the last build without any error, None if none."""
    builds = journal[journal["etape"] == BUILD_STEP]
    good = [
        lines["heure_fin"].max()
        for _, lines in builds.groupby("date_traitement")
        if (lines["statut"] == "ok").all()
    ]
    return _hours(now - max(good)) if good else None


def success_rate(journal: pd.DataFrame, now: datetime) -> float | None:
    """Return the percentage of steps without error over 7 days.

    A step is one execution, whatever its number of lines: dbt writes one per table. A step
    with nothing but skip (no sales file in the batch) had nothing to do: it is not counted.
    """
    recent = _recent(journal, "heure_debut", now)
    outcomes = [
        "error" not in set(lines["statut"])
        for _, lines in recent.groupby(["etape", "date_traitement"])
        if set(lines["statut"]) != {"skip"}
    ]
    return 100 * sum(outcomes) / len(outcomes) if outcomes else None


def runs(journal: pd.DataFrame) -> pd.DataFrame:
    """Group the lines into runs of the chain; the journal has no run number.

    The DAG runs one task at a time and one run at a time, so the lines of a run follow each
    other: a new run starts when a step comes back, or around a failed choice of the batch.

    Args:
        journal: The lines, in writing order.

    Returns:
        One row per run, oldest first: debut, duree_min (first to last line), lignes_lues and
        lignes_rejetees (batch files), etat (réussie, en échec, incomplète).
    """
    numbers: list[int] = []
    seen: dict[str, datetime] = {}
    number = 0
    for etape, date_traitement in zip(journal["etape"], journal["date_traitement"], strict=True):
        again = seen.get(etape, date_traitement) != date_traitement
        if again or CHOICE_STEP in seen or (etape == CHOICE_STEP and seen):
            number += 1
            seen = {}
        seen[etape] = date_traitement
        numbers.append(number)

    rows = []
    for _, lines in journal.groupby(pd.Series(numbers, index=journal.index, dtype="int64")):
        files = lines[lines["etape"].isin(FILE_STEPS)]
        debut = lines["heure_debut"].min()
        if (lines["statut"] == "error").any():
            etat = "en échec"
        elif RUN_STEPS <= set(lines["etape"]):
            etat = "réussie"
        else:
            etat = "incomplète"  # still running, or stopped without a trace
        rows.append(
            {
                "debut": debut,
                "duree_min": (lines["heure_fin"].max() - debut).total_seconds() / 60,
                "lignes_lues": files["lignes_traitees"].sum(),
                "lignes_rejetees": files["lignes_rejetees"].sum(),
                "etat": etat,
            }
        )
    return pd.DataFrame(
        rows, columns=["debut", "duree_min", "lignes_lues", "lignes_rejetees", "etat"]
    )


def longest_run(all_runs: pd.DataFrame, now: datetime) -> float | None:
    """Return the minutes of the longest successful run over 7 days, None if none."""
    good = all_runs[all_runs["etat"] == "réussie"]
    recent = _recent(good, "debut", now)
    return None if recent.empty else float(recent["duree_min"].max())


def reject_rate(journal: pd.DataFrame) -> float | None:
    """Return the percentage of lines rejected in the last successful load of each file."""
    loads = journal[journal["etape"].isin(FILE_STEPS) & (journal["statut"] == "ok")]
    last = loads.drop_duplicates("etape", keep="last")
    read = last["lignes_traitees"].sum()
    return float(100 * last["lignes_rejetees"].sum() / read) if read else None


def backup_age(folder: Path, kind: Literal["full", "snapshots"], now: datetime) -> float | None:
    """Return the hours since the newest backup of a kind began, None if there is none.

    The time is that of the file name, the state of the data it holds: a copied file keeps it.
    Only the names written by ops/backup.sh count.
    """
    name = re.compile(rf"novashop_olap_{kind}_(\d{{8}}T\d{{6}})\.dump")
    stamps = [
        datetime.strptime(match[1], "%Y%m%dT%H%M%S")
        for path in folder.glob("*.dump")
        if (match := name.fullmatch(path.name))
    ]
    return _hours(now - max(stamps)) if stamps else None


def failures(journal: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """List the error lines over 7 days, newest first, without their message."""
    errors = _recent(journal[journal["statut"] == "error"], "heure_debut", now)
    return errors[["heure_debut", "etape", "cible"]].iloc[::-1].reset_index(drop=True)


def indicators(journal: pd.DataFrame, backups: Path, now: datetime) -> list[Indicator]:
    """Compute the six indicators of docs/sla.md.

    Args:
        journal: The lines of the journal.
        backups: The folder of the backups.
        now: The time of the measure, local and naive.

    Returns:
        The indicators, in display order.
    """
    return [
        Indicator(
            "Fraîcheur de l'entrepôt",
            freshness(journal, now),
            26,
            "max",
            "h",
            "Temps écoulé depuis la dernière construction de l'entrepôt sans erreur.",
        ),
        Indicator(
            "Étapes réussies, 7 jours",
            success_rate(journal, now),
            95,
            "min",
            "%",
            "Part des étapes exécutées qui se sont terminées sans erreur.",
        ),
        Indicator(
            "Durée d'un lot, 7 jours",
            longest_run(runs(journal), now),
            10,
            "max",
            "min",
            "La plus longue exécution réussie, de la première à la dernière étape.",
        ),
        Indicator(
            "Lignes rejetées",
            reject_rate(journal),
            1,
            "max",
            "%",
            "Part des lignes refusées au dernier chargement réussi de chaque fichier.",
        ),
        Indicator(
            "Âge de la sauvegarde partielle",
            backup_age(backups, "snapshots", now),
            5,
            "max",
            "h",
            "Historique des clients et des produits, sauvegardé toutes les 4 heures.",
        ),
        Indicator(
            "Âge de la sauvegarde complète",
            backup_age(backups, "full", now),
            25,
            "max",
            "h",
            "Tout l'entrepôt, sauvegardé chaque jour à 12 h 35.",
        ),
    ]
