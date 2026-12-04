"""Typed helpers for reading pandas rows.

pandas-stubs types a row's fields as a wide union, which a strict type checker cannot narrow
without a cast at every use. These helpers make the dynamic nature explicit in one place.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast

import numpy as np
import pandas as pd


def rows(frame: pd.DataFrame) -> Iterator[Any]:
    """Iterate rows as named tuples (``row.column``); field types are dynamic."""
    return cast(Iterator[Any], frame.itertuples(index=False))


def records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Rows as plain dicts, with missing values as None (what the templates expect)."""
    clean = frame.astype(object).where(frame.notna(), None)
    return cast(list[dict[str, Any]], clean.to_dict(orient="records"))


def row_at_max(frame: pd.DataFrame, column: str) -> Any:
    """The first row holding the largest value of ``column``."""
    return frame.iloc[int(np.nanargmax(frame[column].to_numpy(dtype=float)))]


def row_at_min(frame: pd.DataFrame, column: str) -> Any:
    """The first row holding the smallest value of ``column``."""
    return frame.iloc[int(np.nanargmin(frame[column].to_numpy(dtype=float)))]
