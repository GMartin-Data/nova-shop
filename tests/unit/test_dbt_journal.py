"""Journal lines built from the dbt artifacts (synthetic run_results.json and manifest.json)."""

from __future__ import annotations

import csv
import json
import re
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from etl.dbt_journal import SOURCES, dbt_lines, main, mark_journaled, read_build_results

NOW = datetime(2026, 12, 30, 10, 0)
SNAP = "snapshot.nova_shop.snap_clients"
DIM = "model.nova_shop.dim_client"
VIEW = "model.nova_shop.stg_ventes"
TEST = "test.nova_shop.unique_dim_client_client_sk.abc"
SOURCE = "source.nova_shop.oltp_src.clients"
SOURCE_TEST = "test.nova_shop.source_unique_clients_client_id.def"
VIEW_TEST = "test.nova_shop.unique_stg_ventes_vente_id.ghi"

MANIFEST: dict[str, Any] = {
    "sources": {SOURCE: {"schema": "oltp_src", "identifier": "clients"}},
    "nodes": {
        SNAP: {
            "schema": "dev_snapshots",
            "alias": "snap_clients",
            "resource_type": "snapshot",
            "config": {"materialized": "snapshot"},
        },
        DIM: {
            "schema": "dev_marts",
            "alias": "dim_client",
            "resource_type": "model",
            "config": {"materialized": "table"},
        },
        VIEW: {
            "schema": "dev_staging",
            "alias": "stg_ventes",
            "resource_type": "model",
            "config": {"materialized": "view"},
        },
        TEST: {
            "name": "unique_dim_client_client_sk",
            "resource_type": "test",
            "attached_node": DIM,
            "depends_on": {"nodes": [DIM]},
        },
        SOURCE_TEST: {
            "name": "source_unique_clients_client_id",
            "resource_type": "test",
            "attached_node": None,
            "depends_on": {"nodes": [SOURCE]},
        },
        VIEW_TEST: {
            "name": "unique_stg_ventes_vente_id",
            "resource_type": "test",
            "attached_node": VIEW,
            "depends_on": {"nodes": [VIEW]},
        },
    },
}


@pytest.fixture(autouse=True)
def paris(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run in the time zone of the chain: dbt writes its times in UTC."""
    monkeypatch.setenv("TZ", "Europe/Paris")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def result(node: str, status: str, rows: int | None = None, message: str = "") -> dict[str, Any]:
    """Build one entry of run_results.json, executed in one second from 09:00 UTC."""
    timing = [
        {
            "name": "execute",
            "started_at": "2026-12-30T09:00:00.000000Z",
            "completed_at": "2026-12-30T09:00:01.000000Z",
        }
    ]
    return {
        "unique_id": node,
        "status": status,
        "timing": [] if status == "skipped" else timing,
        "adapter_response": {} if rows is None else {"rows_affected": rows},
        "message": message,
    }


def lines(*results: dict[str, Any]) -> list[Any]:
    """Build the lines, every source holding 500 rows."""
    return dbt_lines(
        {"results": list(results)}, MANIFEST, lambda schema, table: 500, "etl2", "dbt_build", NOW
    )


def test_a_snapshot_reads_the_raw_copy() -> None:
    (line,) = lines(result(SNAP, "success", 45))

    assert (line.fichier_entree, line.cible) == ("oltp_src.clients", "dev_snapshots.snap_clients")
    assert (line.lignes_traitees, line.lignes_rejetees, line.statut) == (500, 0, "ok")
    assert line.message == "écrites : 45"


def test_utc_times_of_dbt_become_local_times() -> None:
    (line,) = lines(result(DIM, "success", 500))

    assert line.heure_debut == datetime(2026, 12, 30, 10, 0, 0)
    assert line.heure_fin == datetime(2026, 12, 30, 10, 0, 1)


def test_views_and_passing_tests_write_no_line() -> None:
    assert lines(result(VIEW, "success"), result(TEST, "pass")) == []


def test_a_failed_test_turns_the_line_of_its_table_into_an_error() -> None:
    (line,) = lines(result(DIM, "success", 500), result(TEST, "fail"))

    assert line.statut == "error"
    assert line.message == "écrites : 500 ; tests en échec : unique_dim_client_client_sk"


def test_a_failed_table_is_an_error_with_the_message_of_dbt() -> None:
    (line,) = lines(result(DIM, "error", message="Database Error\n  column absent"))

    assert (line.statut, line.lignes_traitees) == ("error", 0)
    assert line.message == "échec : Database Error column absent"


def test_a_table_skipped_by_dbt_is_a_skip() -> None:
    (line,) = lines(result(DIM, "skipped"))

    assert (line.statut, line.lignes_traitees) == ("skip", 0)
    assert line.heure_debut == line.heure_fin


def test_a_failed_source_test_writes_an_error_line_for_the_source() -> None:
    (error, skipped) = lines(result(SOURCE_TEST, "fail"), result(SNAP, "skipped"))

    assert (error.cible, error.statut) == ("oltp_src.clients", "error")
    assert error.message == "tests en échec : source_unique_clients_client_id"
    assert (skipped.cible, skipped.statut) == ("dev_snapshots.snap_clients", "skip")


def test_a_failed_view_writes_an_error_line() -> None:
    (line,) = lines(result(VIEW, "error", message="column absent"))

    assert (line.cible, line.statut) == ("dev_staging.stg_ventes", "error")
    assert line.message == "échec : column absent"


def test_a_failed_test_on_a_view_writes_an_error_line() -> None:
    (line,) = lines(result(VIEW, "success"), result(VIEW_TEST, "fail"))

    assert (line.cible, line.statut) == ("dev_staging.stg_ventes", "error")
    assert line.message == "tests en échec : unique_stg_ventes_vente_id"


def write_run_results(folder: Path, which: str) -> None:
    """Write a minimal run_results.json, as left by a dbt command."""
    content = json.dumps({"args": {"which": which}, "results": []})
    (folder / "run_results.json").write_text(content, encoding="utf-8")


def test_run_results_of_another_command_are_refused(tmp_path: Path) -> None:
    write_run_results(tmp_path, "compile")

    with pytest.raises(ValueError, match="compile"):
        read_build_results(tmp_path)


def test_a_run_is_journaled_once(tmp_path: Path) -> None:
    # A build stopped before its first node leaves the results of the previous run in place.
    write_run_results(tmp_path, "build")

    assert read_build_results(tmp_path)["results"] == []
    mark_journaled(tmp_path)

    with pytest.raises(FileNotFoundError):
        read_build_results(tmp_path)


def test_a_build_stopped_before_running_leaves_an_error_line(tmp_path: Path) -> None:
    journal = tmp_path / "etl_log.csv"
    with pytest.raises(FileNotFoundError):
        main(["--target-dir", str(tmp_path), "--journal", str(journal), "--pipeline", "a_dag"])
    with journal.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert [(r["pipeline"], r["etape"], r["statut"]) for r in rows] == [
        ("a_dag", "dbt_build", "error")
    ]


def test_every_table_of_the_warehouse_has_a_declared_source() -> None:
    dbt = Path(__file__).parents[2] / "dbt"
    marts = {path.stem for path in (dbt / "models" / "marts").glob("*.sql")}
    text = (dbt / "snapshots" / "_snapshots.yml").read_text(encoding="utf-8")
    snapshots = set(re.findall(r"^  - name: (\w+)$", text, flags=re.MULTILINE))

    assert marts and snapshots
    assert {node.rsplit(".", 1)[1] for node in SOURCES} == marts | snapshots
