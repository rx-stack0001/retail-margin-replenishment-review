"""End-to-end checks on synthetic data: the pipeline must find exactly the planted defects."""

from __future__ import annotations

import pandas as pd
import pytest

from retail_review import metrics, pipeline
from retail_review.synthetic import PRICES_PUBLISHED_FROM, ROUNDED_MONTHS, SHARED_INVOICE_IDS_FROM
from tests.conftest import Built


def _rule(built: Built, rule_id: str) -> pd.Series:
    dq = built.result.tables["dq_results"].set_index("rule_id")
    return dq.loc[rule_id]


def test_every_planted_duplicate_is_removed_and_attributed(built: Built) -> None:
    q = built.metrics["quality"]
    assert q["duplicate_lines"] == built.summary.duplicate_rows
    assert q["cross_file_duplicate_lines"] == built.summary.cross_file_duplicates
    assert q["within_file_duplicate_lines"] == built.summary.within_file_duplicates
    assert q["raw_lines"] == built.summary.rows_written
    assert q["clean_lines"] == built.summary.distinct_lines
    assert q["overlap_files"] == 3  # the repeated last part of 2023, 2024 and 2025


def test_returns_and_missing_categories_are_counted(built: Built) -> None:
    assert built.metrics["quality"]["returns_lines"] == built.summary.returns
    assert int(_rule(built, "DQ05")["rows_failed"]) == built.summary.lines_without_category


def test_source_incidents_are_detected_from_the_data(built: Built) -> None:
    q = built.metrics["quality"]
    expected = [f"{y}-{m:02d}-01" for y, m in sorted(ROUNDED_MONTHS)]
    assert q["price_incident_months"] == expected
    assert q["volume_truncated_months"] == expected
    assert q["unpriced_from"] == "2023-01-01"
    last_unpriced = (pd.Timestamp(PRICES_PUBLISHED_FROM) - pd.offsets.MonthBegin(1)).date()
    assert q["unpriced_through"] == last_unpriced.isoformat()
    assert q["invoice_id_reuse_from"] == SHARED_INVOICE_IDS_FROM.isoformat()
    assert q["observed_markup"] == pytest.approx(0.5)
    assert q["price_conflicts"] == 0


@pytest.mark.parametrize("rule_id", ["DQ06", "DQ07", "DQ14", "DQ16", "DQ17", "DQ18"])
def test_planted_master_data_defects_are_flagged(built: Built, rule_id: str) -> None:
    assert int(_rule(built, rule_id)["rows_failed"]) > 0


@pytest.mark.parametrize("rule_id", pipeline.CONTRACT_RULES)
def test_data_contract_rules_pass(built: Built, rule_id: str) -> None:
    assert int(_rule(built, rule_id)["rows_failed"]) == 0
    assert _rule(built, rule_id)["status"] == "pass"


def test_control_totals_tie_and_the_bridge_closes(built: Built) -> None:
    t = built.result.tables
    assert bool(t["control_totals"]["fact_ties_to_clean"].all())
    pvm = built.metrics["pvm"]
    effects = sum(pvm[k] for k in ("volume", "mix", "price", "new_skus", "discontinued_skus"))
    assert pvm["prior"] + effects == pytest.approx(pvm["current"], abs=0.01)
    assert pvm["largest_effect"] in {"Volume", "Mix", "Price", "New SKUs", "Discontinued SKUs"}


def test_abc_classes_follow_the_cut_offs(built: Built) -> None:
    abc = built.metrics["abc"]
    assert sum(abc[c]["skus"] for c in "ABC") == built.metrics["ttm"]["active_skus"]
    assert sum(abc[c]["margin_share"] for c in "ABC") == pytest.approx(1.0)
    assert abc["A"]["margin_share"] >= built.config.analysis.abc_a_share
    sku = built.result.tables["sku_performance"].sort_values("margin_rank")
    order = {"A": 0, "B": 1, "C": 2}
    ranks = sku[sku["gross_margin"] > 0]["abc_class"].map(order)
    assert ranks.is_monotonic_increasing  # A before B before C down the margin ranking


def test_long_tail_candidates_obey_every_rule(built: Built) -> None:
    a = built.config.analysis
    tail = built.result.tables["long_tail_candidates"]
    assert len(tail) == built.metrics["long_tail"]["candidate_skus"] > 0
    assert (tail["abc_class"] == "C").all()
    assert (tail["stores_ordering"] <= a.long_tail_max_stores).all()
    assert (tail["weeks_with_orders"] <= a.long_tail_max_weeks).all()
    assert not tail["category_group"].isin(a.long_tail_excluded_groups).any()
    assert not tail["is_one_off_purchase"].any()
    assert built.metrics["long_tail"]["one_off_excluded"] > 0  # planted barrel picks were held back


def test_windows_come_from_the_data(built: Built) -> None:
    assert built.metrics["ttm_label"] == "Jul 2025 to Jun 2026"
    assert built.metrics["last_complete_month"] == "2026-06-01"
    assert built.metrics["data_from"] == built.summary.first_date.isoformat()  # type: ignore[union-attr]


def test_forecast_and_policy_are_produced(built: Built) -> None:
    f = built.metrics["forecast"]
    assert f["total_champion"] in {"ETS", "Seasonal naive"}
    assert len(f["next_months"]) == built.config.forecast.horizon_months
    assert 0 < f["total_wape_naive"] < 0.5
    assert built.metrics["replenishment"]["skus"] <= built.config.replenishment.top_n_skus
    assert built.metrics["replenishment"]["safety_stock_value"] > 0


def test_reloading_the_warehouse_gives_the_same_numbers(built: Built) -> None:
    again = metrics.collect(pipeline.load_result(built.config), built.config)
    for key in ("quality", "ttm", "abc", "long_tail", "pvm", "forecast", "replenishment"):
        assert again[key] == built.metrics[key]


def test_load_result_without_a_warehouse_fails_clearly(built: Built) -> None:
    missing = built.config.with_paths(warehouse=built.config.paths.raw_dir / "none.duckdb")
    with pytest.raises(pipeline.PipelineError, match="No warehouse"):
        pipeline.load_result(missing)


def test_verify_rejects_a_broken_contract(built: Built) -> None:
    tables = dict(built.result.tables)
    dq = tables["dq_results"].copy()
    dq.loc[dq["rule_id"] == "DQ03", "rows_failed"] = 1
    tables["dq_results"] = dq
    with pytest.raises(pipeline.PipelineError, match="DQ03"):
        pipeline.verify(tables)


def test_verify_rejects_a_bridge_that_does_not_close(built: Built) -> None:
    tables = dict(built.result.tables)
    pvm = tables["price_volume_mix"].copy()
    pvm.loc[pvm["step"] == "Volume", "amount"] += 100
    tables["price_volume_mix"] = pvm
    with pytest.raises(pipeline.PipelineError, match="does not close"):
        pipeline.verify(tables)


def test_verify_rejects_a_fact_table_that_does_not_tie(built: Built) -> None:
    tables = dict(built.result.tables)
    totals = tables["control_totals"].copy()
    totals.loc[0, "fact_ties_to_clean"] = False
    tables["control_totals"] = totals
    with pytest.raises(pipeline.PipelineError, match="does not tie"):
        pipeline.verify(tables)


def test_sql_files_are_all_run_in_order_and_documented(built: Built) -> None:
    on_disk = sorted(p.name for p in built.config.paths.sql_dir.glob("*.sql"))
    assert on_disk == [*pipeline.SQL_BEFORE_WINDOWS, *pipeline.SQL_AFTER_WINDOWS]
    for name in on_disk:
        header = (built.config.paths.sql_dir / name).read_text(encoding="utf-8")[:600]
        assert all(word in header for word in ("Purpose", "Inputs", "Outputs")), name
