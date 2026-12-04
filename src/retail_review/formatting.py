"""Number and date formatting shared by every output, so the same figure reads the same way."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pandas as pd


def money(value: float | None, digits: int = 1) -> str:
    """$418.1M, $646K, $1,234. Negative values keep the sign: -$1.6M."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    sign = "-" if value < 0 else ""
    v = abs(value)
    if v >= 1e9:
        return f"{sign}${v / 1e9:.{digits}f}B"
    if v >= 1e6:
        return f"{sign}${v / 1e6:.{digits}f}M"
    if v >= 1e4:
        return f"{sign}${v / 1e3:.0f}K"
    return f"{sign}${v:,.0f}"


def signed_money(value: float, digits: int = 1) -> str:
    """+$17.2M or -$10.1M."""
    text = money(value, digits)
    return text if text.startswith("-") else "+" + text


def pct(value: float | None, digits: int = 1) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value * 100:.{digits}f}%"


def signed_pct(value: float, digits: int = 1) -> str:
    """+3.3%, -7.2%, and 0.0% (never -0.0%) for values that round to zero."""
    rounded = round(value * 100, digits)
    sign = "+" if rounded > 0 else "-" if rounded < 0 else ""
    return f"{sign}{abs(rounded):.{digits}f}%"


def trend(value: float, digits: int = 1) -> str:
    """-0.0148 -> 'down 1.5%'; 0.02 -> 'up 2.0%'."""
    if value == 0:
        return "flat"
    return ("up " if value > 0 else "down ") + pct(abs(value), digits)


def num(value: float | int | None, digits: int = 0) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value:,.{digits}f}"


def compact(value: float) -> str:
    """1.2M, 46K, 950: for axis ticks and tight table cells."""
    v = abs(value)
    sign = "-" if value < 0 else ""
    if v >= 1e9:
        return f"{sign}{v / 1e9:.1f}B"
    if v >= 1e6:
        return f"{sign}{v / 1e6:.1f}M"
    if v >= 1e3:
        return f"{sign}{v / 1e3:.0f}K"
    return f"{sign}{v:.0f}"


def month(value: Any) -> str:
    """'2025-11-01' -> 'Nov 2025'."""
    return str(pd.Timestamp(value).strftime("%b %Y"))


def month_list(values: list[Any]) -> str:
    labels = [month(v) for v in values]
    if len(labels) <= 1:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def day(value: Any) -> str:
    """'2026-11-30' -> 'November 30, 2026'."""
    ts = pd.Timestamp(value)
    return f"{ts:%B} {ts.day}, {ts.year}"


def iso(value: Any) -> str:
    """Any date-like value -> '2026-11-30'."""
    return str(pd.Timestamp(value).date().isoformat())


FILTERS: dict[str, Callable[..., str]] = {
    "money": money,
    "signed_money": signed_money,
    "pct": pct,
    "signed_pct": signed_pct,
    "trend": trend,
    "num": num,
    "compact": compact,
    "month": month,
    "month_list": month_list,
    "day": day,
    "iso": iso,
}
