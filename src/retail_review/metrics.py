"""Headline metrics: the single source for every number quoted in the README, memo and report.

Nothing downstream types a number by hand. Documents are rendered from ``metrics.json``, so a
rebuild on new data updates every figure at once.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from retail_review import __version__
from retail_review.config import Config
from retail_review.frames import records, row_at_max, row_at_min, rows
from retail_review.pipeline import BuildResult


def collect(result: BuildResult, config: Config) -> dict[str, Any]:
    t = result.tables
    w = result.windows
    totals = t["control_totals"]
    dq = t["dq_results"]
    rule = {r["rule_id"]: r for r in records(dq)}
    health = t["field_health_by_month"]
    sku = t["sku_performance"]
    tail = t["long_tail_summary"].iloc[0]
    pvm = t["price_volume_mix"].set_index("step")["amount"].astype(float)
    volatility = t["category_volatility"]
    accounts = t["key_accounts"]
    monthly_dup = t["monthly_raw_vs_clean"]
    pricing = t["pricing_reference"].iloc[0]

    raw_lines = int(totals["raw_lines"].sum())
    clean_lines = int(totals["clean_lines"].sum())
    clean_sales = float(totals["clean_sales"].sum())
    duplicate_sales = float(totals["duplicate_sales"].sum())
    worst_month = row_at_max(monthly_dup, "overstatement")
    dup_files = t["duplicate_lines_by_file"]
    dup_total = int(dup_files["duplicate_rows"].sum())
    cross_file = int(dup_files["repeated_from_other_files"].sum())
    # The parts that hold at least 1% of the cross-file repeats: the overlapping export parts.
    overlap = dup_files[dup_files["repeated_from_other_files"] >= max(0.01 * cross_file, 1)]

    unpriced = health[health["priced_lines"] == 0]
    incident = health[(health["priced_lines"] > 0) & ~health["is_price_reliable"]]
    repeats = health[health["invoice_id_repeats"]]
    truncated = health[health["is_volume_truncated"]]

    ttm_sales = float(sku["net_sales"].sum())
    ttm_margin = float(sku["gross_margin"].sum())
    abc = {}
    for cls in ("A", "B", "C"):
        part = sku[sku["abc_class"] == cls]
        abc[cls] = {
            "skus": len(part),
            "sku_share": len(part) / len(sku),
            "margin": float(part["gross_margin"].sum()),
            "margin_share": float(part["gross_margin"].sum()) / ttm_margin,
            "sales": float(part["net_sales"].sum()),
        }

    margin_at_risk = float(tail["margin_at_risk"])
    candidates = int(tail["candidate_skus"])
    a = config.analysis
    slow_c = sku[
        (sku["abc_class"] == "C")
        & (sku["stores_ordering"] <= a.long_tail_max_stores)
        & (sku["weeks_with_orders"] <= a.long_tail_max_weeks)
        & ~sku["category_group"].isin(a.long_tail_excluded_groups)
    ]
    one_off = slow_c[slow_c["is_one_off_purchase"].astype(bool)]
    scenarios = []
    for rate in config.analysis.substitution_rates:
        lost = margin_at_risk * (1 - rate)
        scenarios.append(
            {
                "substitution_rate": rate,
                "net_margin_lost": lost,
                "breakeven_cost_per_sku": lost / candidates if candidates else None,
            }
        )

    effects = pvm.drop(["Prior window sales", "Current window sales"])
    largest_effect = str(effects.abs().idxmax())

    fc = result.forecast
    total_rows = records(fc.accuracy[fc.accuracy["category_group"] == "All categories"])
    total_wape = {r["model"]: float(r["wape"]) for r in total_rows}
    total_champion = next(str(r["model"]) for r in total_rows if r["is_champion"])
    champions = fc.accuracy[fc.accuracy["is_champion"]]
    groups = champions[champions["category_group"] != "All categories"]
    total_future = fc.future[fc.future["category_group"] == "All categories"]

    policy = result.reorder_policy
    lines_ttm = float(volatility["order_lines"].sum())
    split_ttm = float(volatility["split_case_lines"].sum())
    material = volatility[volatility["order_lines"] >= 0.01 * lines_ttm]
    top_split = row_at_max(material, "split_case_share")
    groups_only = volatility[~volatility["category_group"].isin(["Unclassified", "Unmapped"])]
    named = accounts[accounts["chain"] != "Independent & other"]

    metrics: dict[str, Any] = {
        "project_version": __version__,
        "synthetic": False,  # set to True by the demo, which runs on generated data
        "built_on": result.built_on.isoformat(),
        "data_from": w.min_date.isoformat(),
        "data_through": w.max_date.isoformat(),
        "last_complete_month": w.last_complete_month.isoformat(),
        "ttm_label": w.ttm_label,
        "prior_ttm_label": w.prior_ttm_label,
        "abc_a_share": config.analysis.abc_a_share,
        "abc_b_share": config.analysis.abc_b_share,
        "source": {
            "publisher": config.source.publisher,
            "licence": config.source.licence,
            "licence_url": config.source.licence_url,
            "years": sorted(config.source.datasets),
        },
        "quality": {
            "raw_lines": raw_lines,
            "clean_lines": clean_lines,
            "duplicate_lines": raw_lines - clean_lines,
            "duplicate_share": (raw_lines - clean_lines) / raw_lines,
            "duplicate_sales": duplicate_sales,
            "naive_overstatement": duplicate_sales / clean_sales,
            "cross_file_duplicate_lines": cross_file,
            "cross_file_share": cross_file / dup_total if dup_total else 0.0,
            "overlap_files": len(overlap),
            "overlap_file_names": [str(f) for f in overlap["source_file"]],
            "overlap_share_of_cross_file": (
                float(overlap["repeated_from_other_files"].sum()) / cross_file
                if cross_file
                else 0.0
            ),
            "within_file_duplicate_lines": dup_total - cross_file,
            "worst_month": _iso(worst_month["month_start"]),
            "worst_month_overstatement": float(worst_month["overstatement"]),
            "rules_total": len(dq),
            "rules_passed": int((dq["status"] == "pass").sum()),
            "rules_with_issues": int((dq["status"] == "issue").sum()),
            "rules_info": int((dq["status"] == "info").sum()),
            "months": len(health),
            "months_price_unusable": len(unpriced) + len(incident),
            "unpriced_from": _iso(unpriced["order_month"].min()) if len(unpriced) else None,
            "unpriced_through": _iso(unpriced["order_month"].max()) if len(unpriced) else None,
            "unpriced_share": float(rule["DQ09"]["share_failed"]),
            "price_incident_months": [_iso(m) for m in incident["order_month"]],
            "price_incident_lines": int(rule["DQ10"]["rows_failed"]),
            "price_incident_sales": float(rule["DQ10"]["dollars_affected"]),
            "volume_truncated_lines": int(rule["DQ11"]["rows_failed"]),
            "volume_truncated_months": [_iso(m) for m in truncated["order_month"]],
            "invoice_id_reuse_from": _iso(repeats["order_month"].min()) if len(repeats) else None,
            "returns_lines": int(rule["DQ08"]["rows_failed"]),
            "returns_sales": float(rule["DQ08"]["dollars_affected"]),
            "observed_markup": float(pricing["observed_markup"]),
            "share_at_fifty_percent_markup": float(pricing["share_at_fifty_percent"]),
            "price_conflicts": int(rule["DQ15"]["rows_failed"]),
        },
        "annual_net_sales": {str(int(r.order_year)): float(r.clean_sales) for r in rows(totals)},
        "ttm": {
            "net_sales": ttm_sales,
            "gross_margin": ttm_margin,
            "margin_rate": ttm_margin / ttm_sales,
            "imputed_margin_share": float(sku["imputed_margin"].sum()) / ttm_margin,
            "bottles": float(sku["bottles"].sum()),
            "active_skus": len(sku),
            "order_lines": lines_ttm,
            "split_case_share": split_ttm / lines_ttm,
        },
        "abc": abc,
        "long_tail": {
            "candidate_skus": candidates,
            "candidate_sku_share": float(tail["candidate_sku_share"]),
            "margin_at_risk": margin_at_risk,
            "margin_at_risk_share": float(tail["margin_at_risk_share"]),
            "sales_at_risk": float(tail["sales_at_risk"]),
            "order_lines": int(tail["candidate_order_lines"]),
            "order_line_share": float(tail["order_line_share"]),
            "max_stores": config.analysis.long_tail_max_stores,
            "max_weeks": config.analysis.long_tail_max_weeks,
            "excluded_groups": list(a.long_tail_excluded_groups),
            "one_off_excluded": len(one_off),
            "one_off_excluded_margin": float(one_off["gross_margin"].sum()),
            "one_off_skus_ttm": int(sku["is_one_off_purchase"].astype(bool).sum()),
            "scenarios": scenarios,
        },
        "pvm": {
            "prior": float(pvm["Prior window sales"]),
            "volume": float(pvm["Volume"]),
            "mix": float(pvm["Mix"]),
            "price": float(pvm["Price"]),
            "new_skus": float(pvm["New SKUs"]),
            "discontinued_skus": float(pvm["Discontinued SKUs"]),
            "current": float(pvm["Current window sales"]),
            "change": float(pvm["Current window sales"] - pvm["Prior window sales"]),
            "change_share": float(pvm["Current window sales"] / pvm["Prior window sales"] - 1),
            "largest_effect": largest_effect,
            "largest_effect_amount": float(pvm[largest_effect]),
        },
        "forecast": {
            "folds": config.forecast.cv_folds,
            "months_per_fold": config.forecast.holdout_months,
            "total_wape_ets": total_wape["ETS"],
            "total_wape_naive": total_wape["Seasonal naive"],
            "total_champion": total_champion,
            "groups_scored": len(groups),
            "groups_ets_wins": int((groups["model"] == "ETS").sum()),
            "next_months": [
                {
                    "month": _iso(r.month_start),
                    "forecast": float(r.forecast),
                    "lower": float(r.lower),
                    "upper": float(r.upper),
                }
                for r in rows(total_future)
            ],
            "next_total": float(total_future["forecast"].sum()),
        },
        "replenishment": {
            "skus": len(policy),
            "lead_time_weeks": config.replenishment.lead_time_weeks,
            "service_level": config.replenishment.service_level,
            "safety_stock_value": float(policy["safety_stock_value"].sum()),
            "median_cv": float(policy["cv_weekly"].median()),
        },
        "volatility": {
            "steadiest_group": str(row_at_min(groups_only, "median_cv")["category_group"]),
            "steadiest_cv": float(groups_only["median_cv"].min()),
            "most_erratic_group": str(row_at_max(groups_only, "median_cv")["category_group"]),
            "most_erratic_cv": float(groups_only["median_cv"].max()),
            "top_split_group": str(top_split["category_group"]),
            "top_split_share": float(top_split["split_case_share"]),
        },
        "accounts": {
            "independent_share": float(
                accounts.loc[accounts["chain"] == "Independent & other", "share_of_sales"].sum()
            ),
            "top_chain": str(named.iloc[0]["chain"]) if len(named) else None,
            "top_chain_share": float(named.iloc[0]["share_of_sales"]) if len(named) else None,
            "top_chain_growth": _float(named.iloc[0]["growth"]) if len(named) else None,
            "top3_named_share": float(named.head(3)["share_of_sales"].sum()),
        },
        "timings_seconds": {k: round(v, 1) for k, v in result.timings.items()},
    }
    return metrics


def write_json(metrics: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metrics, indent=2, default=_json_default) + "\n", encoding="utf-8")


def write_tables(result: BuildResult, directory: Path) -> list[Path]:
    """Write every result table to CSV for reviewers who want the numbers behind the charts."""
    directory.mkdir(parents=True, exist_ok=True)
    frames = dict(result.tables)
    frames["forecast_backtest"] = result.forecast.backtest
    frames["forecast_accuracy"] = result.forecast.accuracy
    frames["forecast_next_months"] = result.forecast.future
    frames["reorder_policy"] = result.reorder_policy
    written = []
    for name, frame in frames.items():
        path = directory / f"{name}.csv"
        frame.to_csv(path, index=False, float_format="%.6g")
        written.append(path)
    return written


def _iso(value: Any) -> str:
    return str(pd.Timestamp(value).date().isoformat())


def _float(value: Any) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def _json_default(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Not JSON serialisable: {type(value).__name__}")
