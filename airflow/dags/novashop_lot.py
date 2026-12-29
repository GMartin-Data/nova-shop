"""DAG novashop_lot: load one batch, from the CSV files to the warehouse.

Every day, or on demand with a batch: airflow dags trigger novashop_lot --conf '{"lot": "lot2"}'.
Each task runs a command of the project in its own environment (/opt/nova/.venv): Airflow
orders, logs and alerts, the logic stays in etl/ and dbt/. In etl_log.csv, pipeline is the
dag_id and etape the task_id.
"""

from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param

from etl.alert import alert_on_failure

DAG_ID = "novashop_lot"
PROJECT = "/opt/nova"
BIN = f"{PROJECT}/.venv/bin"


def command(task_id: str, bash_command: str, **options: str) -> BashOperator:
    """Create a task that runs a command from the project folder, with $LOT set.

    Args:
        task_id: The step name, also written in the journal.
        bash_command: The command; it reads the batch in $LOT, never by templating.
        **options: Other options of the operator.

    Returns:
        The task.
    """
    return BashOperator(
        task_id=task_id,
        bash_command=bash_command,
        cwd=PROJECT,
        env={"LOT": "{{ ti.xcom_pull(task_ids='choisir_lot') }}"},
        append_env=True,
        **options,
    )


def load_file(fichier: str) -> BashOperator:
    """Create the ETL 1 task of a batch file, named after it."""
    return command(
        fichier,
        f'{BIN}/python -m etl --lot "$LOT" --fichier {fichier} --pipeline {DAG_ID}',
    )


with DAG(
    dag_id=DAG_ID,
    description="Un lot : CSV, base de production, entrepôt, journal",
    doc_md=__doc__,
    # At noon the computer is likely on; before the full backup of 12:35.
    schedule="0 12 * * *",
    start_date=pendulum.datetime(2026, 12, 1, tz="Europe/Paris"),
    catchup=False,
    # etl_log.csv has no lock: one run, and in it one task, at a time.
    max_active_runs=1,
    max_active_tasks=1,
    params={
        "lot": Param(
            None,
            type=["null", "string"],
            pattern=r"^lot[0-9]+$",
            description="Lot à charger ; vide : le premier non chargé, sinon le dernier",
        )
    },
    default_args={
        # No retry: a failure comes from the data or the setup, and each try is journaled.
        "retries": 0,
        "execution_timeout": timedelta(minutes=10),
        "on_failure_callback": alert_on_failure,
    },
):
    choisir_lot = BashOperator(
        task_id="choisir_lot",
        bash_command=f'{BIN}/python -m etl.lots choose --lot "$DEMANDE"'
        f" --pipeline {DAG_ID} --etape choisir_lot",
        cwd=PROJECT,
        env={"DEMANDE": "{{ params.lot or '' }}"},
        append_env=True,
    )
    categories = load_file("categories")
    produits = load_file("produits")
    clients = load_file("clients")
    ventes = load_file("ventes")
    el_oltp_to_olap = command(
        "el_oltp_to_olap",
        f"{BIN}/python -m etl.warehouse --pipeline {DAG_ID} --etape el_oltp_to_olap",
    )
    # The whole project: snapshots, models, and the tests of the raw copy before the facts.
    dbt_build = command("dbt_build", f"{BIN}/dbt build --target prod")
    # one_done: runs after a failed build too, but not when the build never started.
    journal_dbt = command(
        "journal_dbt",
        f"{BIN}/python -m etl.dbt_journal --pipeline {DAG_ID} --etape dbt_build",
        trigger_rule="one_done",
    )
    marquer_lot = command(
        "marquer_lot",
        f'{BIN}/python -m etl.lots mark --lot "$LOT" --pipeline {DAG_ID} --etape marquer_lot',
    )

    choisir_lot >> [categories, clients]
    categories >> produits
    [produits, clients] >> ventes
    ventes >> el_oltp_to_olap >> dbt_build >> journal_dbt
    [dbt_build, journal_dbt] >> marquer_lot
