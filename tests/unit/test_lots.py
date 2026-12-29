"""Choice of the batch to load when the DAG gets none."""

from __future__ import annotations

from pathlib import Path

import pytest

from etl.lots import available_lots, choose_lot


def test_batches_are_listed_in_numeric_order(tmp_path: Path) -> None:
    for name in ("lot10", "lot2", "lot1", "backups", "lot_ancien"):
        (tmp_path / name).mkdir()
    (tmp_path / "lot3").write_text("a file, not a batch")
    assert available_lots(tmp_path) == ["lot1", "lot2", "lot10"]


def test_the_first_batch_not_loaded_is_chosen() -> None:
    assert choose_lot(["lot1", "lot2"], set()) == "lot1"
    assert choose_lot(["lot1", "lot2"], {"lot1"}) == "lot2"


def test_a_missed_batch_goes_before_the_following_ones() -> None:
    assert choose_lot(["lot1", "lot2", "lot3"], {"lot1", "lot3"}) == "lot2"


def test_the_last_batch_is_replayed_when_all_are_loaded() -> None:
    assert choose_lot(["lot1", "lot2"], {"lot1", "lot2"}) == "lot2"


def test_no_batch_at_all_is_an_error() -> None:
    with pytest.raises(ValueError, match="no batch"):
        choose_lot([], set())
