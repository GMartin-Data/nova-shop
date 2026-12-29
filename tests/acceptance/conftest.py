"""Options and connection of the acceptance tests, which read the real warehouse."""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """Declare the batch just loaded and the schema prefix of the dbt target."""
    parser.addoption("--lot", choices=["lot1", "lot2"], help="the last batch loaded")
    parser.addoption(
        "--schema-prefix", default="", help="dev_ for the dbt target dev, empty for prod"
    )


@pytest.fixture(scope="session")
def lot(request: pytest.FixtureRequest) -> str:
    """The last batch loaded; the control values depend on it."""
    value = request.config.getoption("--lot", default=None)
    if value is None:
        pytest.skip("acceptance tests need --lot and a loaded warehouse")
    return value


@pytest.fixture(scope="session")
def warehouse(request: pytest.FixtureRequest, lot: str) -> Iterator[psycopg.Connection]:
    """A read-only session whose search_path covers the marts and the snapshots of the target."""
    prefix = request.config.getoption("--schema-prefix", default="")
    # autocommit: a failing query does not abort the next ones; read-only for the whole session.
    with psycopg.connect(
        dbname="novashop_olap", autocommit=True, options="-c default_transaction_read_only=on"
    ) as conn:
        conn.execute(
            "select set_config('search_path', %s, false)",
            (f"{prefix}marts, {prefix}snapshots, oltp_src",),
        )
        yield conn
