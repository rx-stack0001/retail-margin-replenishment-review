from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from retail_review.config import Config, ConfigError, load_config
from retail_review.windows import AnalysisWindows, add_months, month_end

ROOT = Path(__file__).resolve().parents[1]


def _write_config(tmp_path: Path, analysis_lines: str) -> Path:
    text = (ROOT / "config" / "pipeline.toml").read_text(encoding="utf-8")
    head, _, tail = text.partition("[analysis]")
    _, _, rest = tail.partition("[replenishment]")
    folder = tmp_path / "config"
    folder.mkdir()
    path = folder / "pipeline.toml"
    path.write_text(f"{head}[analysis]\n{analysis_lines}\n[replenishment]{rest}", encoding="utf-8")
    return path


def test_repository_config_loads(config: Config) -> None:
    assert config.paths.root == ROOT
    assert config.paths.sql_dir == ROOT / "sql"
    assert config.source.download_url_for(2025).endswith("/1262/rows.csv")
    assert config.analysis.substitution_rates == (0.0, 0.5, 0.8)  # lists become tuples


def test_unknown_year_is_a_config_error(config: Config) -> None:
    with pytest.raises(ConfigError, match="Known years"):
        config.source.download_url_for(1999)


def test_with_paths_replaces_only_the_given_paths(config: Config, tmp_path: Path) -> None:
    changed = config.with_paths(warehouse=tmp_path / "w.duckdb")
    assert changed.paths.warehouse == tmp_path / "w.duckdb"
    assert changed.paths.raw_dir == config.paths.raw_dir


def test_missing_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.toml")


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        ("abc_a_share = 0.97", "abc_a_share"),
        ("substitution_rates = [1.5]", "substitution_rates"),
        ('one_off_item_pattern = "BARREL("', "regular expression"),
        ("surprise = 1", "Unknown keys"),
    ],
)
def test_invalid_analysis_values_are_rejected(tmp_path: Path, lines: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_config(_write_config(tmp_path, lines))


def test_relative_paths_resolve_against_the_project_root(tmp_path: Path) -> None:
    config = load_config(_write_config(tmp_path, "ttm_months = 12"))
    assert config.paths.warehouse == tmp_path / "data" / "warehouse.duckdb"


# ----------------------------------------------------------------------------- windows
def test_windows_for_data_through_a_month_end() -> None:
    w = AnalysisWindows.from_dates(date(2023, 1, 2), date(2026, 11, 30), 12)
    assert w.last_complete_month == date(2026, 11, 1)
    assert (w.ttm_start, w.ttm_end) == (date(2025, 12, 1), date(2026, 11, 30))
    assert (w.prior_ttm_start, w.prior_ttm_end) == (date(2024, 12, 1), date(2025, 11, 30))
    assert w.ttm_label == "Dec 2025 to Nov 2026"
    assert w.prior_ttm_label == "Dec 2024 to Nov 2025"
    assert set(w.as_variables()) >= {"ttm_start", "ttm_end", "prior_ttm_start", "prior_ttm_end"}


def test_a_partial_last_month_is_left_out() -> None:
    w = AnalysisWindows.from_dates(date(2023, 1, 2), date(2026, 11, 27), 12)
    assert w.last_complete_month == date(2026, 10, 1)
    assert w.ttm_end == date(2026, 10, 31)


def test_no_complete_month_is_an_error() -> None:
    with pytest.raises(ValueError, match="complete month"):
        AnalysisWindows.from_dates(date(2026, 11, 3), date(2026, 11, 20), 12)


def test_dates_in_the_wrong_order_are_an_error() -> None:
    with pytest.raises(ValueError, match="before"):
        AnalysisWindows.from_dates(date(2026, 1, 2), date(2025, 1, 1), 12)


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (date(2024, 1, 31), 1, date(2024, 2, 29)),  # leap year clamp
        (date(2023, 1, 31), 1, date(2023, 2, 28)),
        (date(2025, 12, 15), 1, date(2026, 1, 15)),
        (date(2025, 3, 1), -3, date(2024, 12, 1)),
    ],
)
def test_add_months(start: date, months: int, expected: date) -> None:
    assert add_months(start, months) == expected


def test_month_end() -> None:
    assert month_end(date(2024, 2, 1)) == date(2024, 2, 29)


@given(
    start=st.dates(min_value=date(2000, 1, 1), max_value=date(2030, 12, 31)),
    span=st.integers(min_value=62, max_value=2000),
    ttm=st.integers(min_value=1, max_value=24),
)
def test_windows_are_contiguous_and_the_right_length(start: date, span: int, ttm: int) -> None:
    w = AnalysisWindows.from_dates(start, start + timedelta(days=span), ttm)
    assert w.prior_ttm_end + timedelta(days=1) == w.ttm_start
    assert add_months(w.ttm_start, ttm) == w.ttm_end + timedelta(days=1)
    assert add_months(w.prior_ttm_start, ttm) == w.ttm_start
    assert w.ttm_end <= w.max_date
    assert w.ttm_start.day == 1
