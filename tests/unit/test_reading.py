"""Reading of batch files, on synthetic CSV files written in a temporary directory."""

from __future__ import annotations

from pathlib import Path

import pytest

from etl.reading import read_batch_file


def write_csv(tmp_path: Path, text: str) -> Path:
    """Write a synthetic CSV file and return its path."""
    path = tmp_path / "clients.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_values_are_read_as_text(tmp_path: Path) -> None:
    frame = read_batch_file(write_csv(tmp_path, "client_id,code_postal\n1,06000\n"))

    assert frame.loc[0, "client_id"] == "1"
    assert frame.loc[0, "code_postal"] == "06000"


@pytest.mark.parametrize("value", ["NULL", "NA", "None", "nan", "N/A"])
def test_null_like_words_stay_text(tmp_path: Path, value: str) -> None:
    frame = read_batch_file(write_csv(tmp_path, f"client_id,nom\n1,{value}\n"))

    assert frame.loc[0, "nom"] == value


def test_empty_value_stays_empty_text(tmp_path: Path) -> None:
    frame = read_batch_file(write_csv(tmp_path, "client_id,telephone\n1,\n"))

    assert frame.loc[0, "telephone"] == ""


def test_lines_are_numbered_as_in_the_file(tmp_path: Path) -> None:
    frame = read_batch_file(write_csv(tmp_path, "client_id\n7\n8\n9\n"))

    assert frame["numero_ligne"].tolist() == [2, 3, 4]


def test_accents_are_read_as_utf8(tmp_path: Path) -> None:
    frame = read_batch_file(write_csv(tmp_path, "client_id,prenom\n1,Élodie\n"))

    assert frame.loc[0, "prenom"] == "Élodie"
