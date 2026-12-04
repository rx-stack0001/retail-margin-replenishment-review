"""Orchestrates a build: load -> stage -> audit -> model -> analyse -> forecast -> verify."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from retail_review import forecasting, replenishment
from retail_review.config import Config
from retail_review.frames import records
from retail_review.warehouse import RawLoad, Warehouse
from retail_review.windows import AnalysisWindows

log = logging.getLogger(__name__)

SQL_BEFORE_WINDOWS = (
    "01_stage_order_lines.sql",
    "02_dedupe_order_lines.sql",
    "03_field_health.sql",
)
SQL_AFTER_WINDOWS = (
    "04_dimensions.sql",
    "05_fact_order_lines.sql",
    "06_data_quality.sql",
    "07_control_totals.sql",
    "08_sku_performance.sql",
    "09_long_tail.sql",
    "10_order_volatility.sql",
    "11_demand_series.sql",
    "12_price_volume_mix.sql",
    "13_key_accounts.sql",
)
CONTRACT_RULES = ("DQ03", "DQ04", "DQ21")

# Tables handed to the output writers (Excel, site, documents, Power BI).
RESULT_TABLES = (
    "dq_results",
    "control_totals",
    "monthly_raw_vs_clean",
    "field_health_by_month",
    "duplicate_lines_by_file",
    "pricing_reference",
    "sku_performance",
    "long_tail_candidates",
    "long_tail_summary",
    "category_volatility",
    "sku_demand_stats",
    "monthly_category_sales",
    "price_volume_mix",
    "key_accounts",
)


class PipelineError(RuntimeError):
    """Raised when a control total or a data-contract rule fails."""


@dataclass
class BuildResult:
    windows: AnalysisWindows
    raw_load: RawLoad
    tables: dict[str, pd.DataFrame]
    forecast: forecasting.ForecastResult
    reorder_policy: pd.DataFrame
    timings: dict[str, float] = field(default_factory=dict)
    built_on: date = field(default_factory=date.today)


def build(
    config: Config, *, raw_dir: Path | None = None, threads: int | None = None
) -> BuildResult:
    """Run the full SQL and Python pipeline and return every result table.

    The warehouse is a derived file, so it is rebuilt from scratch: no table from an earlier run
    can survive, and the file does not keep the space of replaced tables.
    """
    timings: dict[str, float] = {}
    started = time.perf_counter()
    warehouse = config.paths.warehouse
    for stale in (warehouse, warehouse.with_name(warehouse.name + ".wal")):
        stale.unlink(missing_ok=True)
    with Warehouse(warehouse, threads=threads) as wh:
        raw_load = wh.load_raw(raw_dir or config.paths.raw_dir)
        for seed in ("category_groups", "chains"):
            wh.load_seed(seed, config.paths.seeds_dir / f"{seed}.csv")
        wh.set_variables(_parameter_variables(config))
        timings["load"] = time.perf_counter() - started

        for name in SQL_BEFORE_WINDOWS:
            timings[name] = wh.run_file(config.paths.sql_dir / name)
            if name.startswith("01_"):
                _check_row_count(wh, raw_load)
                wh.con.execute("DROP TABLE raw_order_lines")  # staging now holds every raw row
        _check_staging(wh)

        min_date, max_date = wh.con.execute(
            "SELECT min(order_date), max(order_date) FROM order_lines"
        ).fetchone() or (None, None)
        if min_date is None or max_date is None:
            raise PipelineError("No order dates could be read")
        windows = AnalysisWindows.from_dates(min_date, max_date, config.analysis.ttm_months)
        wh.set_variables(windows.as_variables())
        log.info("Data %s to %s; trailing window %s", min_date, max_date, windows.ttm_label)

        for name in SQL_AFTER_WINDOWS:
            timings[name] = wh.run_file(config.paths.sql_dir / name)
            if name.startswith("07_"):
                # Raw and staged lines are temporary; only the modelled layer is persisted.
                wh.con.execute("DROP TABLE stg_order_lines")
        tables = {name: wh.table(name) for name in RESULT_TABLES}
        wh.con.execute(
            "CREATE OR REPLACE TABLE build_info AS SELECT ? AS files, ? AS raw_rows, ? AS unmapped",
            [raw_load.files, raw_load.rows, ",".join(raw_load.unmapped_headers)],
        )

    verify(tables)
    result = _analyse(config, windows, raw_load, tables, timings)
    timings["total"] = time.perf_counter() - started
    return result


def load_result(config: Config) -> BuildResult:
    """Rebuild a BuildResult from an existing warehouse without reloading the raw files."""
    if not config.paths.warehouse.exists():
        raise PipelineError(f"No warehouse at {config.paths.warehouse}; run `retail-review build`")
    with Warehouse(config.paths.warehouse) as wh:
        tables = {name: wh.table(name) for name in RESULT_TABLES}
        min_date, max_date = wh.con.execute(
            "SELECT min(order_date), max(order_date) FROM fact_order_lines"
        ).fetchone() or (None, None)
        info = wh.con.execute("SELECT files, raw_rows, unmapped FROM build_info").fetchone()
    if min_date is None or max_date is None or info is None:
        raise PipelineError("The warehouse is incomplete; run `retail-review build` again")
    windows = AnalysisWindows.from_dates(min_date, max_date, config.analysis.ttm_months)
    raw_load = RawLoad(int(info[0]), int(info[1]), tuple(filter(None, str(info[2]).split(","))))
    verify(tables)
    return _analyse(config, windows, raw_load, tables, {})


def _analyse(
    config: Config,
    windows: AnalysisWindows,
    raw_load: RawLoad,
    tables: dict[str, pd.DataFrame],
    timings: dict[str, float],
) -> BuildResult:
    t0 = time.perf_counter()
    forecast = forecasting.run(tables["monthly_category_sales"], config.forecast)
    timings["forecast"] = time.perf_counter() - t0
    policy = replenishment.policy_table(tables["sku_demand_stats"], config.replenishment)
    return BuildResult(windows, raw_load, tables, forecast, policy, timings)


def verify(tables: dict[str, pd.DataFrame]) -> None:
    """Fail the build if any control total or data-contract rule is broken."""
    totals = tables["control_totals"]
    if not bool(totals["fact_ties_to_clean"].all()):
        raise PipelineError("Fact table does not tie to the de-duplicated lines:\n" + str(totals))

    failed = {r["rule_id"]: int(r["rows_failed"]) for r in records(tables["dq_results"])}
    broken = [r for r in CONTRACT_RULES if failed[r] > 0]
    if broken:
        raise PipelineError(f"Data contract broken by rule(s) {', '.join(broken)}")

    bridge = tables["price_volume_mix"].set_index("step")["amount"].astype(float)
    effects = bridge.drop(["Prior window sales", "Current window sales"]).sum()
    gap = abs(bridge["Prior window sales"] + effects - bridge["Current window sales"])
    if gap > 0.01:
        raise PipelineError(f"Price-volume-mix bridge does not close (gap {gap:,.2f})")

    sku = tables["sku_performance"]
    if not sku["abc_class"].isin(["A", "B", "C"]).all():
        raise PipelineError("Unexpected ABC class value")


def _check_row_count(wh: Warehouse, raw_load: RawLoad) -> None:
    staged = int(wh.scalar("SELECT count(*) FROM stg_order_lines"))
    if staged != raw_load.rows:
        raise PipelineError(f"Staging has {staged} rows but {raw_load.rows} were loaded")


def _check_staging(wh: Warehouse) -> None:
    staged = int(wh.scalar("SELECT count(*) FROM stg_order_lines"))
    clean = int(wh.scalar("SELECT count(*) FROM order_lines"))
    duplicates = int(
        wh.scalar("SELECT coalesce(sum(duplicate_rows), 0) FROM duplicate_lines_by_file")
    )
    if clean + duplicates != staged:
        raise PipelineError("De-duplication lost rows: clean + duplicates != staged")
    log.info(
        "%s raw lines -> %s distinct (%s duplicates)",
        f"{staged:,}",
        f"{clean:,}",
        f"{duplicates:,}",
    )


def _parameter_variables(config: Config) -> dict[str, float | int | str | tuple[str, ...]]:
    a = config.analysis
    return {
        "abc_a_share": a.abc_a_share,
        "abc_b_share": a.abc_b_share,
        "long_tail_max_stores": a.long_tail_max_stores,
        "long_tail_max_weeks": a.long_tail_max_weeks,
        "long_tail_excluded_groups": a.long_tail_excluded_groups,
        "one_off_item_pattern": a.one_off_item_pattern,
        "price_rounding_threshold": a.price_rounding_threshold,
    }
