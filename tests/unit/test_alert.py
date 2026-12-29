"""Discord alert: what it says, what it never says, and that it never raises."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from typing import Any

import pytest

from etl.alert import alert_message, alert_on_failure

CONTEXT: dict[str, Any] = {
    "task_instance": SimpleNamespace(dag_id="novashop_lot", task_id="clients", run_id="manual__1"),
    "exception": RuntimeError("Key (email)=(someone@example.com) already exists"),
}


@pytest.fixture
def webhook(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    """A local receiver standing for Discord; gives the JSON bodies received."""
    received: list[dict[str, Any]] = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append({"agent": self.headers["User-Agent"], **json.loads(body)})
            self.send_response(204)
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", f"http://127.0.0.1:{server.server_port}/hook")
    yield received
    server.shutdown()
    server.server_close()


def test_the_message_names_the_pipeline_and_the_step() -> None:
    message = alert_message("novashop_lot", "clients", "manual__1", "RuntimeError")
    for expected in ("novashop_lot", "clients", "manual__1", "RuntimeError"):
        assert expected in message


def test_a_failure_is_posted_without_the_text_of_the_exception(
    webhook: list[dict[str, Any]],
) -> None:
    alert_on_failure(CONTEXT)
    assert len(webhook) == 1
    assert "novashop_lot" in webhook[0]["content"] and "clients" in webhook[0]["content"]
    # A database error can quote a row: personal data stays in the local logs.
    assert "someone@example.com" not in json.dumps(webhook[0])
    # Discord refuses the default agent of urllib.
    assert "urllib" not in webhook[0]["agent"]


@pytest.mark.parametrize("url", ["not-a-url/s3cret", "http://127.0.0.1:9/s3cret"])
def test_a_failed_post_is_logged_without_the_secret_url(
    url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", url)
    with caplog.at_level(logging.INFO):
        alert_on_failure(CONTEXT)
    assert "alert not sent" in caplog.text
    assert "s3cret" not in caplog.text


def test_a_missing_url_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    alert_on_failure(CONTEXT)
    assert "DISCORD_WEBHOOK_URL" in caplog.text
