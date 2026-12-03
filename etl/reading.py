"""Read a batch CSV file: every value as text, each row numbered as its line in the file."""

from __future__ import annotations

from pathlib import Path

import pandas as pd


def read_batch_file(path: Path) -> pd.DataFrame:
    """Read a batch CSV file without interpreting any value.

    Args:
        path: The CSV file (UTF-8, comma separated, one header line).

    Returns:
        One row per record, every value as text (an empty value stays ""), and numero_ligne,
        the line of the record in the file (the header is line 1).
    """
    # dtype=str keeps "06000"; keep_default_na=False keeps "NULL", "NA", "None"... as text.
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8")
    # Record rank + 1 is the line in the file: true while no value spans several lines and no
    # line is blank (checked on the batches; pandas would skip a blank line).
    frame.insert(0, "numero_ligne", range(2, 2 + len(frame)))
    return frame
