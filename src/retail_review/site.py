"""Static report site (GitHub Pages ready): index, memo and data-quality pages, data downloads."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import pandas as pd
from markdown_it import MarkdownIt
from markupsafe import Markup

from retail_review import charts
from retail_review.config import Config
from retail_review.documents import environment, render_memo, render_quality_report
from retail_review.formatting import money, month, pct, signed_pct
from retail_review.frames import records, rows
from retail_review.pipeline import BuildResult

DQ_BUCKETS = ("Unclassified", "Unmapped")  # data-quality buckets, reported in the audit instead


def sensitivity(
    sku: pd.DataFrame, config: Config, thresholds: tuple[int, ...] = (5, 10, 20)
) -> dict[str, Any]:
    """Net margin given up by store threshold and substitution rate (same rule as the SQL)."""
    a = config.analysis
    levels = sorted({*thresholds, a.long_tail_max_stores})
    rows = []
    for threshold in levels:
        mask = (
            (sku["abc_class"] == "C")
            & (sku["stores_ordering"] <= threshold)
            & (sku["weeks_with_orders"] <= a.long_tail_max_weeks)
            & ~sku["category_group"].isin(a.long_tail_excluded_groups)
            & ~sku["is_one_off_purchase"].astype(bool)
        )
        at_risk = float(sku.loc[mask, "gross_margin"].sum())
        rows.append(
            {
                "threshold": threshold,
                "values": [at_risk * (1 - rate) for rate in a.substitution_rates],
            }
        )
    return {"rates": list(a.substitution_rates), "rows": rows}


def build_site(
    result: BuildResult,
    metrics: dict[str, Any],
    config: Config,
    site_dir: Path,
    *,
    tables_dir: Path,
    workbook: Path | None,
    synthetic: bool = False,
) -> Path:
    if site_dir.resolve().is_relative_to(tables_dir.resolve()):
        raise ValueError(f"The site folder {site_dir} is inside the tables folder {tables_dir}")
    site_dir.mkdir(parents=True, exist_ok=True)
    env = environment()
    t = result.tables
    context = {
        "m": metrics,
        "charts": _charts(result, metrics),
        "tables": _tables(result),
        "sensitivity": sensitivity(t["sku_performance"], config),
        "synthetic": synthetic,
        "repository_url": _repository_url(),
    }
    (site_dir / "index.html").write_text(
        env.get_template("report.html.j2").render(**context), encoding="utf-8"
    )

    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    for name, title, text in (
        ("memo.html", "Recommendation memo", render_memo(metrics)),
        ("data-quality.html", "Data-quality report", render_quality_report(metrics, result)),
    ):
        body = Markup(md.render(text))  # noqa: S704 - markdown-it escapes raw HTML (html=False)
        page = env.get_template("page.html.j2").render(title=title, body=body, synthetic=synthetic)
        (site_dir / name).write_text(page, encoding="utf-8")

    data_dir = site_dir / "data"
    if data_dir.exists():
        shutil.rmtree(data_dir)
    shutil.copytree(tables_dir, data_dir)
    files = sorted(p.name for p in data_dir.iterdir() if p.is_file())
    listing = "\n".join(f"- [{name}]({name})" for name in files)
    page = f"# Result tables\n\nEvery table the report uses, as CSV.\n\n{listing}\n"
    body = Markup(md.render(page))  # noqa: S704 - markdown-it escapes raw HTML (html=False)
    (data_dir / "index.html").write_text(
        env.get_template("page.html.j2").render(
            title="Result tables", body=body, synthetic=synthetic
        ),
        encoding="utf-8",
    )
    if workbook is not None and workbook.exists():
        downloads = site_dir / "downloads"
        downloads.mkdir(exist_ok=True)
        shutil.copy2(workbook, downloads / workbook.name)
    (site_dir / ".nojekyll").touch()
    return site_dir / "index.html"


def _repository_url() -> str | None:
    """On GitHub Actions the repository is known, so the report can link back to it."""
    repo = os.environ.get("GITHUB_REPOSITORY")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    return f"{server}/{repo}" if repo else None


def _money_tick(value: float) -> str:
    """Axis labels that stay distinct at any scale: $0, $500K, $1.5M, $410M."""
    sign, v = ("-" if value < 0 else ""), abs(value)
    if v >= 1e6:
        return f"{sign}${v / 1e6:,.1f}".rstrip("0").rstrip(".") + "M"
    if v >= 1e3:
        return f"{sign}${v / 1e3:,.0f}K"
    return f"{sign}${v:,.0f}"


def _millions(value: float) -> str:
    return f"${value / 1e6:,.1f}M"


def _charts(result: BuildResult, metrics: dict[str, Any]) -> dict[str, Markup]:
    t = result.tables
    out: dict[str, str] = {}

    dup = t["monthly_raw_vs_clean"].sort_values("month_start")
    labels = [month(v) for v in dup["month_start"]]
    out["raw_vs_clean"] = charts.line_chart(
        "Monthly net sales as published and after removing duplicate lines",
        labels,
        [
            charts.LineSeries(
                "As published", dup["raw_sales"].astype(float).tolist(), "var(--series-2)"
            ),
            charts.LineSeries(
                "De-duplicated", dup["clean_sales"].astype(float).tolist(), "var(--series-1)"
            ),
        ],
        value_format=_millions,
        tick_format=_money_tick,
        tick_every=6,
        zero_based=True,
    )

    health = t["field_health_by_month"].sort_values("order_month")
    statuses = [
        "missing" if r.priced_lines == 0 else ("healthy" if r.is_price_reliable else "rounded")
        for r in rows(health)
    ]
    out["price_health"] = charts.status_strip(
        "Price-field status by month",
        [month(v) for v in health["order_month"]],
        statuses,
    )

    sku = t["sku_performance"].sort_values("margin_rank")
    step = max(1, len(sku) // 200)
    curve = sku.iloc[::step]
    xs = [0.0, *curve["cumulative_sku_share"].astype(float).tolist(), 1.0]
    ys = [0.0, *curve["cumulative_margin_share"].astype(float).tolist(), 1.0]
    a = metrics["abc"]["A"]
    out["concentration"] = charts.curve_chart(
        "Cumulative share of gross margin against cumulative share of SKUs",
        xs,
        ys,
        marker=(
            a["sku_share"],
            a["margin_share"],
            f"{pct(a['sku_share'], 0)} of SKUs → {pct(a['margin_share'], 0)} of margin",
        ),
        x_title="Share of SKUs, ranked by margin",
        y_title="Share of margin",
    )

    groups = _margin_by_group(result)
    groups = groups[~groups["category_group"].isin(DQ_BUCKETS)]
    out["margin_by_group"] = charts.hbar_chart(
        "Gross margin by category group",
        groups["category_group"].tolist(),
        groups["gross_margin"].astype(float).tolist(),
        value_format=_millions,
        notes=[pct(v, 0) for v in groups["share"]],
        width=charts.HALF_WIDTH,
    )

    by_group = _tail_by_group(result)
    out["tail_by_group"] = charts.hbar_chart(
        "Delisting candidates by category group",
        by_group["category_group"].tolist(),
        by_group["skus"].astype(float).tolist(),
        value_format=lambda v: f"{v:,.0f} SKUs",
        notes=[money(v) for v in by_group["gross_margin"]],
        width=charts.HALF_WIDTH,
    )

    pvm = t["price_volume_mix"].sort_values("step_order")
    steps = [
        (str(r.step), float(r.amount), "total" if r.step_order in (1, 7) else "change")
        for r in rows(pvm)
    ]
    out["bridge"] = charts.waterfall_chart(
        "Price-volume-mix bridge from the prior trailing year to the current one",
        steps,
        value_format=lambda v: money(v),
        tick_format=_money_tick,
    )

    monthly = t["monthly_category_sales"]
    total = (
        monthly[monthly["category_group"] == "All categories"].sort_values("month_start").tail(24)
    )
    future = result.forecast.future
    ahead = future[future["category_group"] == "All categories"].sort_values("month_start")
    months = [month(v) for v in total["month_start"]] + [month(v) for v in ahead["month_start"]]
    n_hist, n_future = len(total), len(ahead)
    actual = total["net_sales"].astype(float).tolist() + [None] * n_future
    bridge_point = float(total["net_sales"].iloc[-1])
    forecast = [None] * (n_hist - 1) + [bridge_point] + ahead["forecast"].astype(float).tolist()
    lower = [None] * (n_hist - 1) + [bridge_point] + ahead["lower"].astype(float).tolist()
    upper = [None] * (n_hist - 1) + [bridge_point] + ahead["upper"].astype(float).tolist()
    out["forecast"] = charts.line_chart(
        "Monthly net sales for the last two years and the forecast for the next months",
        months,
        [
            charts.LineSeries("Actual", actual, "var(--series-1)", end_label=False),
            charts.LineSeries(
                "Forecast", forecast, "var(--series-2)", dashed=True, band=(lower, upper)
            ),
        ],
        value_format=_millions,
        tick_format=_money_tick,
        tick_every=3,
    )

    vol = t["category_volatility"]
    vol = vol[~vol["category_group"].isin(DQ_BUCKETS)].sort_values("median_cv")
    out["volatility"] = charts.hbar_chart(
        "Median coefficient of variation of weekly orders per store, by category group",
        vol["category_group"].tolist(),
        vol["median_cv"].astype(float).tolist(),
        value_format=lambda v: f"{v:.2f}",
    )

    accounts = t["key_accounts"].head(10)
    notes = [f"{pct(r.share_of_sales, 1)} · {_growth_label(r.growth)}" for r in rows(accounts)]
    out["accounts"] = charts.hbar_chart(
        "Share of trailing-year net sales by account",
        accounts["chain"].tolist(),
        accounts["net_sales"].astype(float).tolist(),
        value_format=_millions,
        notes=notes,
    )
    return {k: Markup(v) for k, v in out.items()}  # noqa: S704 - built from escaped parts in charts.py


def _tail_by_group(result: BuildResult) -> pd.DataFrame:
    tail = result.tables["long_tail_candidates"]
    return (
        tail.groupby("category_group", as_index=False)
        .agg(skus=("item_number", "count"), gross_margin=("gross_margin", "sum"))
        .sort_values(["skus", "category_group"], ascending=[False, True])
    )


def _margin_by_group(result: BuildResult) -> pd.DataFrame:
    sku = result.tables["sku_performance"]
    groups = (
        sku.groupby("category_group", as_index=False)[["net_sales", "gross_margin"]]
        .sum()
        .sort_values("gross_margin", ascending=False)
    )
    groups = groups[groups["gross_margin"] > 0]
    groups["share"] = groups["gross_margin"] / groups["gross_margin"].sum()
    return groups


def _growth_label(value: Any) -> str:
    if value is None or pd.isna(value):
        return "new"
    return signed_pct(float(value), 1)


def _item_label(row: Any) -> str:
    """Item description with its bottle size, so sizes of one product can be told apart."""
    size = getattr(row, "bottle_volume_ml", None)
    if size is None or pd.isna(size):
        return str(row.item_description)
    return f"{row.item_description} ({int(size):,} ml)"


def _tables(result: BuildResult) -> dict[str, list[dict[str, Any]]]:
    t = result.tables
    health = t["field_health_by_month"].sort_values("order_month")
    labels = {"missing": "Missing", "healthy": "Healthy", "rounded": "Rounded to whole dollars"}
    price_rows = []
    for r in rows(health):
        status = (
            "missing" if r.priced_lines == 0 else ("healthy" if r.is_price_reliable else "rounded")
        )
        price_rows.append(
            {
                "month": month(r.order_month),
                "status_label": labels[status],
                "lines": int(r.line_count),
            }
        )
    scores = result.forecast.accuracy
    wape = {(r["category_group"], r["model"]): float(r["wape"]) for r in records(scores)}
    champions = {r["category_group"]: r["model"] for r in records(scores) if r["is_champion"]}
    accuracy_rows = [
        {
            "category_group": group,
            "ets": wape[(group, "ETS")],
            "naive": wape[(group, "Seasonal naive")],
            "champion": champion,
        }
        for group, champion in sorted(champions.items())
    ]
    accounts = t["key_accounts"].copy()
    accounts["growth_label"] = [_growth_label(v) for v in accounts["growth"]]
    vol = t["category_volatility"]
    vol = vol[~vol["category_group"].isin(DQ_BUCKETS)].sort_values("median_cv")
    tail = t["long_tail_candidates"].head(8).copy()
    tail["item_label"] = [_item_label(r) for r in rows(tail)]
    policy = result.reorder_policy.head(12).copy()
    policy["item_label"] = [_item_label(r) for r in rows(policy)]
    return {
        "raw_vs_clean": records(t["monthly_raw_vs_clean"]),
        "price_health": price_rows,
        "dq": records(t["dq_results"]),
        "margin_by_group": records(_margin_by_group(result)),
        "tail": records(tail),
        "tail_by_group": records(_tail_by_group(result)),
        "bridge": records(t["price_volume_mix"].sort_values("step_order")),
        "accuracy": accuracy_rows,
        "policy": records(policy),
        "volatility": records(vol),
        "accounts": records(accounts),
    }


__all__ = ["build_site", "sensitivity"]
