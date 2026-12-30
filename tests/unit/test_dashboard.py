"""The Streamlit page, run without a browser on a synthetic data folder."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest
from test_sli import write_run, write_step

APP = str(Path(__file__).parents[2] / "dashboard" / "app.py")


def test_page_shows_the_six_indicators(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    start = datetime.now() - timedelta(hours=3)
    write_run(tmp_path / "etl_log.csv", start)
    write_step(tmp_path / "etl_log.csv", "categories", start + timedelta(hours=1), ("error",))
    monkeypatch.setenv("NOVASHOP_DATA_DIR", str(tmp_path))

    app = AppTest.from_file(APP).run()

    assert not app.exception
    assert len(app.metric) == 6
    assert app.metric[5].value == "—"  # no backup in this folder
    assert len(app.dataframe) == 2  # runs, failures


def test_page_opens_without_any_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOVASHOP_DATA_DIR", str(tmp_path))

    app = AppTest.from_file(APP).run()

    assert not app.exception
    assert [metric.value for metric in app.metric] == ["—"] * 6
