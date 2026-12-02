"""Pin the pandas behaviour the ETL relies on: CSV values read as text stay untouched."""

from __future__ import annotations

import io

import pandas as pd


def test_read_csv_as_text_keeps_leading_zero() -> None:
    csv = io.StringIO("client_id,code_postal\n1,06000\n2,75001\n")

    df = pd.read_csv(csv, dtype=str)

    assert df["code_postal"].tolist() == ["06000", "75001"]
