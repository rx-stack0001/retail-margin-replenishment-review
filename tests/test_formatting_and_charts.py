from __future__ import annotations

import itertools
import json
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from retail_review import charts
from retail_review.formatting import (
    compact,
    day,
    money,
    month,
    month_list,
    num,
    pct,
    signed_money,
    signed_pct,
    trend,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (418_057_839.27, "$418.1M"),
        (646_400.5, "$646K"),
        (9_953.0, "$9,953"),
        (-1_610_533.36, "-$1.6M"),
        (2.4e9, "$2.4B"),
        (None, "n/a"),
        (float("nan"), "n/a"),
    ],
)
def test_money(value: float | None, expected: str) -> None:
    assert money(value) == expected


def test_percent_and_trend_formats() -> None:
    assert pct(0.13152) == "13.2%"
    assert pct(0.0035, 2) == "0.35%"
    assert trend(-0.0148) == "down 1.5%"
    assert trend(0.02) == "up 2.0%"
    assert trend(0) == "flat"
    assert signed_money(17_248_659.69) == "+$17.2M"
    assert signed_money(-7_614_947.82) == "-$7.6M"


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.033, "+3.3%"), (-0.072, "-7.2%"), (-0.00004, "0.0%"), (0.00004, "0.0%"), (0.0, "0.0%")],
)
def test_signed_pct_never_prints_minus_zero(value: float, expected: str) -> None:
    assert signed_pct(value) == expected


@given(st.floats(min_value=-10, max_value=10, allow_nan=False))
def test_signed_pct_sign_matches_the_rounded_value(value: float) -> None:
    text = signed_pct(value)
    rounded = round(value * 100, 1)
    assert text.startswith("+") == (rounded > 0)
    assert text.startswith("-") == (rounded < 0)


def test_dates_and_counts() -> None:
    assert month("2025-11-01") == "Nov 2025"
    assert month_list(["2025-11-01", "2025-12-01", "2026-01-01"]) == (
        "Nov 2025, Dec 2025 and Jan 2026"
    )
    assert month_list(["2025-11-01"]) == "Nov 2025"
    assert month_list([]) == ""
    assert day("2026-11-30") == "November 30, 2026"
    assert num(1_509_047) == "1,509,047"
    assert compact(1_509_047) == "1.5M"
    assert compact(6_744) == "7K"


# ----------------------------------------------------------------------------- charts
@given(
    lo=st.floats(min_value=-1e9, max_value=1e9, allow_nan=False),
    width=st.floats(min_value=1e-3, max_value=1e9, allow_nan=False),
)
def test_nice_ticks_cover_the_range_evenly(lo: float, width: float) -> None:
    hi = lo + width
    ticks = charts.nice_ticks(lo, hi)
    assert ticks[0] <= lo + 1e-6 * max(1.0, abs(lo))
    assert ticks[-1] >= hi - 1e-6 * max(1.0, abs(hi))
    steps = {round(b - a, 6) for a, b in itertools.pairwise(ticks)}
    assert len(ticks) >= 2
    assert max(steps) - min(steps) <= 1e-6 * max(1.0, max(steps))


def test_nice_ticks_reject_infinite_bounds() -> None:
    with pytest.raises(ValueError, match="finite"):
        charts.nice_ticks(0, float("inf"))


def test_labels_are_escaped_everywhere() -> None:
    evil = '<script>alert("x")</script>'
    svg = charts.hbar_chart(evil, [evil, "B"], [3.0, 1.0], value_format=str, notes=[evil, "ok"])
    svg += charts.line_chart(
        evil,
        [evil, "Feb"],
        [charts.LineSeries(evil, [1.0, 2.0], "var(--series-1)")],
        value_format=str,
        tick_format=str,
    )
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg


def test_line_chart_hover_payload_is_valid_json() -> None:
    svg = charts.line_chart(
        "Sales",
        ["Jan", "Feb", "Mar"],
        [
            charts.LineSeries("Actual", [1.0, 2.0, None], "var(--series-1)"),
            charts.LineSeries("Forecast", [None, 2.0, 3.0], "var(--series-2)", dashed=True),
        ],
        value_format=lambda v: f"{v:.1f}",
        tick_format=lambda v: f"{v:.0f}",
    )
    raw = re.search(r"data-series='([^']*)'", svg)
    assert raw is not None
    payload = json.loads(raw.group(1).replace("&quot;", '"').replace("&#x27;", "'"))
    assert payload["labels"] == ["Jan", "Feb", "Mar"]
    assert payload["series"][0]["values"] == ["1.0", "2.0", None]
    assert "top" in payload
    assert 'stroke-dasharray="5 4"' in svg


def test_end_labels_do_not_repeat_or_collide() -> None:
    placed = charts._spread_labels([(0, 100, "$36.0M"), (0, 101, "$36.0M"), (0, 105, "$30.1M")])
    assert [text for _, _, text in placed] == ["$36.0M", "$30.1M"]
    assert placed[1][1] - placed[0][1] >= 15


def test_waterfall_draws_one_bar_per_step() -> None:
    steps = [("Prior", 100.0, "total"), ("Volume", -10.0, "change"), ("New", 5.0, "change"),
             ("Current", 95.0, "total")]  # fmt: skip
    svg = charts.waterfall_chart("Bridge", steps, value_format=str, tick_format=str)
    assert svg.count('class="mark bar"') == 4
    assert svg.count('class="break"') == 2  # truncated axis is marked on both totals


def test_status_strip_has_one_cell_per_month() -> None:
    svg = charts.status_strip("Health", ["Jan 2025", "Feb 2025"], ["missing", "healthy"])
    assert svg.count('class="mark cell') == 2
    assert "status-healthy" in svg
