"""Every failed command leaves an error line, even when Airflow stops it (SIGTERM, timeout)."""

from __future__ import annotations

import csv
import os
import signal
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import NoReturn

import psycopg
import pytest

from etl import __main__ as etl1
from etl import lots, warehouse


@pytest.fixture(autouse=True)
def restore_sigterm() -> Iterator[None]:
    """The commands install a handler: put back the one of pytest."""
    previous = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, previous)


def killed(*args: object, **kwargs: object) -> NoReturn:
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(5)
    raise AssertionError("SIGTERM was ignored")


def refused(*args: object, **kwargs: object) -> NoReturn:
    raise psycopg.OperationalError("connection refused")


def run(main: Callable[[Sequence[str]], int], argv: list[str], journal: Path) -> list[list[str]]:
    """Run a command that must fail; return pipeline, step and status of its journal lines."""
    try:
        code = main([*argv, "--journal", str(journal), "--pipeline", "a_dag"])
    except Exception:
        code = 1
    assert code == 1
    with journal.open(encoding="utf-8", newline="") as file:
        return [[r["pipeline"], r["etape"], r["statut"]] for r in csv.DictReader(file)]


@pytest.mark.parametrize("connect", [killed, refused])
@pytest.mark.parametrize(
    ("main", "argv", "etape"),
    [
        (etl1.main, ["--lot", "lot1", "--fichier", "clients"], "clients"),
        (warehouse.main, ["--etape", "el"], "el"),
        (lots.main, ["choose", "--etape", "choisir_lot"], "choisir_lot"),
        (lots.main, ["mark", "--lot", "lot1", "--etape", "marquer_lot"], "marquer_lot"),
    ],
)
def test_a_failure_leaves_one_error_line(
    main: Callable[[Sequence[str]], int],
    argv: list[str],
    etape: str,
    connect: Callable[..., NoReturn],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(psycopg, "connect", connect)
    assert run(main, argv, tmp_path / "etl_log.csv") == [["a_dag", etape, "error"]]
