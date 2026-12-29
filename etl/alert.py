"""Discord alert on a failed Airflow task: the on_failure_callback of the DAG.

Standard library only: this module is imported by Airflow, whose environment has none of the
dependencies of the project. The webhook URL is a secret read from DISCORD_WEBHOOK_URL; it
never appears in a log. The message does not give the cause: a database error can quote a row,
and Discord is an external service.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from collections.abc import Mapping
from typing import Any

logger = logging.getLogger(__name__)

TIMEOUT_S = 10


def alert_message(dag_id: str, task_id: str, run_id: str) -> str:
    """Write the text of the alert.

    Args:
        dag_id: The pipeline that failed.
        task_id: The step that failed.
        run_id: The run, to find it in the Airflow interface.

    Returns:
        The message, in Discord markdown.
    """
    return (
        f"🔴 **Échec** du pipeline `{dag_id}`, étape `{task_id}`\n"
        f"Exécution : `{run_id}`\n"
        "Détail : journal `etl_log.csv` et logs de la tâche dans Airflow."
    )


def alert_on_failure(context: Mapping[str, Any]) -> None:
    """Post the alert of a failed task; log, never raise, when it cannot be sent.

    Args:
        context: The context given by Airflow to its callbacks.
    """
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        logger.error("alert not sent: DISCORD_WEBHOOK_URL is not set")
        return
    task = context["task_instance"]
    content = alert_message(task.dag_id, task.task_id, task.run_id)
    try:
        request = urllib.request.Request(
            url,
            data=json.dumps({"content": content}).encode(),
            # Discord refuses the default agent of urllib (403).
            headers={"Content-Type": "application/json", "User-Agent": "novashop-alert/1.0"},
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            logger.info("alert sent: HTTP %d", response.status)
    except Exception as exc:
        # The type and the HTTP code only: the text of some errors contains the URL.
        code = getattr(exc, "code", "no response")
        logger.error("alert not sent: %s (%s)", type(exc).__name__, code)
