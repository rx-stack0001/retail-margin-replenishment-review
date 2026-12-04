"""The Excel decision model: live formulas a reviewer can change, cross-checked against SQL.

Design rules (standard financial-model conventions):
- Blue text = an input or a value pasted from the pipeline; black = formula; green = a link to
  another sheet; yellow fill = a key assumption a reviewer is expected to change.
- Every assumption sits in one named cell on the Inputs sheet and formulas refer to it by name.
- Only functions that Excel 2007+ and LibreOffice both evaluate are used (INDEX/MATCH, SUMIFS,
  SUMPRODUCT, NORMSINV), so the workbook can be recalculated and verified headlessly.
- The Checks sheet recomputes key results with formulas and compares them with the pipeline's
  numbers. At the default inputs every check must read OK.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import Reference, ScatterChart, Series
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.worksheet import Worksheet

from retail_review.config import Config
from retail_review.frames import rows
from retail_review.pipeline import BuildResult

FONT = "Arial"
BLUE = "0000FF"
GREEN = "008000"
HEADER_FILL = PatternFill("solid", start_color="DDE6F0")
INPUT_FILL = PatternFill("solid", start_color="FFFF00")
THIN = Side(style="thin", color="C2C2C2")

MONEY = '$#,##0;($#,##0);"-"'
MONEY_CENTS = '$#,##0.00;($#,##0.00);"-"'
PCT = '0.0%;(0.0%);"-"'
PCT2 = '0.00%;(0.00%);"-"'
COUNT = '#,##0;(#,##0);"-"'
DECIMAL = '#,##0.0;(#,##0.0);"-"'

SKU_HEADER_ROW = 4

# SKU_Data column letters by meaning, so formulas on other sheets never hard-code a letter.
SKU = {
    "item": "A",
    "description": "B",
    "size": "C",
    "group": "D",
    "vendor": "E",
    "sales": "F",
    "margin": "G",
    "bottles": "H",
    "lines": "I",
    "split": "J",
    "stores": "K",
    "weeks": "L",
    "one_off": "M",
    "cum_margin": "N",
    "cum_share": "O",
    "share_before": "P",
    "abc": "Q",
    "candidate": "R",
    "sku_share": "S",
}


@dataclass(frozen=True)
class InputCell:
    name: str
    label: str
    value: Any
    fmt: str
    note: str


def build_workbook(
    result: BuildResult, metrics: dict[str, Any], config: Config, path: Path
) -> Path:
    wb = Workbook()
    wb.remove(wb.active)  # type: ignore[arg-type]
    cover = wb.create_sheet("Cover")
    _inputs_sheet(wb, config)
    sku_rows = _sku_sheet(wb, result.tables["sku_performance"])
    _pareto_sheet(wb, sku_rows)
    _rationalization_sheet(wb, sku_rows, config)
    policy_rows = _reorder_sheet(wb, result.reorder_policy)
    forecast_cells = _forecast_sheet(wb, result)
    _pvm_sheet(wb, result.tables["price_volume_mix"])
    _quality_sheet(wb, result.tables["dq_results"])
    _checks_sheet(wb, metrics, sku_rows, policy_rows, forecast_cells, config)
    _cover_sheet(wb, cover, metrics, config)

    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
    wb.calculation.fullCalcOnLoad = True  # Excel recalculates every formula when it opens the file
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


# ----------------------------------------------------------------------------- sheets
def _inputs_sheet(wb: Workbook, config: Config) -> Worksheet:
    ws: Worksheet = wb.create_sheet("Inputs")
    a, r = config.analysis, config.replenishment
    excluded = a.long_tail_excluded_groups[0] if a.long_tail_excluded_groups else ""
    middle_rate = sorted(a.substitution_rates)[len(a.substitution_rates) // 2]
    cells = [
        InputCell(
            "abc_a_share",
            "ABC: cumulative margin share that closes class A",
            a.abc_a_share,
            PCT,
            "Policy choice. Pipeline default.",
        ),
        InputCell(
            "abc_b_share",
            "ABC: cumulative margin share that closes class B",
            a.abc_b_share,
            PCT,
            "Policy choice. Pipeline default.",
        ),
        InputCell(
            "tail_max_stores",
            "Delisting: at most this many stores ordering",
            a.long_tail_max_stores,
            COUNT,
            "Assumption.",
        ),
        InputCell(
            "tail_max_weeks",
            "Delisting: in at most this many weeks",
            a.long_tail_max_weeks,
            COUNT,
            "Assumption.",
        ),
        InputCell(
            "tail_excluded_group",
            "Delisting: group never proposed (slow by design)",
            excluded,
            "@",
            "Assumption: gift packs and special orders.",
        ),
        InputCell(
            "substitution_rate",
            "Share of delisted demand that moves to other SKUs",
            middle_rate,
            PCT,
            "Assumption. Try 0% to 80%.",
        ),
        InputCell(
            "lead_time_weeks",
            "Supplier lead time into the state warehouse (weeks)",
            r.lead_time_weeks,
            DECIMAL,
            "Assumption: no lead-time data is published.",
        ),
        InputCell(
            "service_level", "Target cycle service level", r.service_level, PCT, "Policy choice."
        ),
    ]
    _title(
        ws, "Inputs", "Change the yellow cells. Every formula in the workbook reads them by name."
    )
    _header(ws, 3, ["Input", "Value", "Note"])
    for i, cell in enumerate(cells, start=4):
        ws.cell(i, 1, cell.label)
        value = ws.cell(i, 2, cell.value)
        value.font = Font(name=FONT, color=BLUE)
        value.fill = INPUT_FILL
        value.number_format = cell.fmt
        ws.cell(i, 3, cell.note)
        wb.defined_names[cell.name] = DefinedName(cell.name, attr_text=f"Inputs!$B${i}")
    _widths(ws, [56, 26, 46])
    _font_all(ws)
    return ws


def _sku_sheet(wb: Workbook, sku: pd.DataFrame) -> int:
    """Values from the pipeline (blue) plus formula columns that re-derive ABC and candidates."""
    ws = wb.create_sheet("SKU_Data")
    c = SKU
    _title(
        ws,
        "SKU scorecard, trailing twelve months",
        f"Columns A-{c['one_off']} are pipeline output (blue). Columns {c['cum_margin']}-"
        f"{c['sku_share']} are formulas that re-derive the ABC class and delisting flag from the "
        "Inputs sheet.",
    )
    headers = [
        "Item",
        "Description",
        "Size (ml)",
        "Category group",
        "Vendor",
        "Net sales ($)",
        "Gross margin ($)",
        "Bottles",
        "Order lines",
        "Split-case lines",
        "Stores ordering",
        "Weeks with orders",
        "One-off purchase (1 = single-barrel pick)",
        "Cumulative margin ($)",
        "Cumulative margin share",
        "Share before this SKU",
        "ABC class",
        "Delisting candidate",
        "Cumulative SKU share",
    ]
    _header(ws, SKU_HEADER_ROW, headers)
    data = sku.sort_values("margin_rank")
    first = SKU_HEADER_ROW + 1
    last = first + len(data) - 1
    total_margin = f'SUMIF(${c["margin"]}${first}:${c["margin"]}${last},">0")'
    for offset, row in enumerate(rows(data)):
        r = first + offset
        values = [
            str(row.item_number),
            row.item_description,
            _size(row.bottle_volume_ml),
            row.category_group,
            row.vendor_name,
            float(row.net_sales),
            float(row.gross_margin),
            float(row.bottles),
            int(row.order_lines),
            int(row.split_case_lines),
            int(row.stores_ordering),
            int(row.weeks_with_orders),
            int(bool(row.is_one_off_purchase)),
        ]
        for col, v in enumerate(values, start=1):
            ws.cell(r, col, v).font = Font(name=FONT, color=BLUE)
        margin = f"{c['margin']}{r}"
        previous = f"{c['cum_margin']}{r - 1}" if r > first else "0"
        ws[f"{c['cum_margin']}{r}"] = f"={previous}+MAX({margin},0)"
        ws[f"{c['cum_share']}{r}"] = f"={c['cum_margin']}{r}/{total_margin}"
        ws[f"{c['share_before']}{r}"] = f"=({c['cum_margin']}{r}-MAX({margin},0))/{total_margin}"
        before = f"{c['share_before']}{r}"
        ws[f"{c['abc']}{r}"] = (
            f'=IF({margin}<=0,"C",IF({before}<abc_a_share,"A",IF({before}<abc_b_share,"B","C")))'
        )
        ws[f"{c['candidate']}{r}"] = (
            f'=IF(AND({c["abc"]}{r}="C",{c["stores"]}{r}<=tail_max_stores,'
            f"{c['weeks']}{r}<=tail_max_weeks,{c['group']}{r}<>tail_excluded_group,"
            f"{c['one_off']}{r}=0),1,0)"
        )
        ws[f"{c['sku_share']}{r}"] = f"=(ROW()-{SKU_HEADER_ROW})/{len(data)}"
    formats = {
        "size": COUNT,
        "sales": MONEY,
        "margin": MONEY,
        "bottles": COUNT,
        "lines": COUNT,
        "split": COUNT,
        "stores": COUNT,
        "weeks": COUNT,
        "one_off": "0",
        "cum_margin": MONEY,
        "cum_share": PCT,
        "share_before": PCT,
        "candidate": "0",
        "sku_share": PCT,
    }
    for key, fmt in formats.items():
        for r in range(first, last + 1):
            ws[f"{c[key]}{r}"].number_format = fmt
    ws.freeze_panes = ws.cell(first, 3)
    ws.auto_filter.ref = f"A{SKU_HEADER_ROW}:{c['sku_share']}{last}"
    _widths(ws, [10, 40, 9, 24, 28, 14, 14, 11, 11, 12, 11, 11, 14, 15, 12, 12, 8, 11, 12])
    _font_all(ws)
    return last


def _size(value: Any) -> int | None:
    return None if value is None or pd.isna(value) else int(value)


def _pareto_sheet(wb: Workbook, last: int) -> None:
    ws = wb.create_sheet("Pareto")
    first = SKU_HEADER_ROW + 1
    _title(ws, "Margin concentration (ABC)", "Counts and sums of the formula columns on SKU_Data.")
    _header(ws, 3, ["Class", "SKUs", "Share of SKUs", "Gross margin ($)", "Share of margin"])
    for i, cls in enumerate(("A", "B", "C"), start=4):
        ws.cell(i, 1, cls)
        abc = f"SKU_Data!${SKU['abc']}${first}:${SKU['abc']}${last}"
        margin = f"SKU_Data!${SKU['margin']}${first}:${SKU['margin']}${last}"
        ws.cell(i, 2, f"=COUNTIF({abc},A{i})").number_format = COUNT
        ws.cell(i, 3, f"=B{i}/SUM($B$4:$B$6)").number_format = PCT
        ws.cell(i, 4, f"=SUMIF({abc},A{i},{margin})")
        ws.cell(i, 4).number_format = MONEY
        ws.cell(i, 5, f"=D{i}/SUM($D$4:$D$6)").number_format = PCT
    ws.cell(7, 1, "Total").font = Font(name=FONT, bold=True)
    for col, fmt in ((2, COUNT), (3, PCT), (4, MONEY), (5, PCT)):
        letter = get_column_letter(col)
        ws.cell(7, col, f"=SUM({letter}4:{letter}6)").number_format = fmt

    chart = ScatterChart()
    chart.title = "Cumulative share of margin by share of SKUs"
    chart.style = 13
    chart.x_axis.title = "Share of SKUs (ranked by margin)"
    chart.y_axis.title = "Share of gross margin"
    chart.x_axis.number_format = "0%"
    chart.y_axis.number_format = "0%"
    chart.x_axis.scaling.min = 0
    chart.x_axis.scaling.max = 1
    chart.y_axis.scaling.min = 0
    chart.y_axis.scaling.max = 1
    xs = Reference(wb["SKU_Data"], min_col=_col(SKU["sku_share"]), min_row=first, max_row=last)
    ys = Reference(wb["SKU_Data"], min_col=_col(SKU["cum_share"]), min_row=first, max_row=last)
    series = Series(ys, xs, title="Cumulative margin share")
    series.marker.symbol = "none"
    series.smooth = False
    chart.series.append(series)
    chart.legend = None
    chart.roundedCorners = False
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    for title in (chart.title, chart.x_axis.title, chart.y_axis.title):
        if title is not None and hasattr(title, "overlay"):
            title.overlay = False
    chart.height, chart.width = 9, 16
    ws.add_chart(chart, "G3")
    _widths(ws, [10, 10, 14, 18, 16])
    _font_all(ws)


def _rationalization_sheet(wb: Workbook, last: int, config: Config) -> None:
    ws = wb.create_sheet("Rationalization")
    first = SKU_HEADER_ROW + 1

    def rng(key: str) -> str:
        col = SKU[key]
        return f"SKU_Data!${col}${first}:${col}${last}"

    _title(
        ws,
        "Long-tail rationalization",
        "Delisting candidates are class-C SKUs ordered by few stores in few weeks (see Inputs), "
        "excluding the excluded group and single-barrel picks.",
    )
    rows = [
        ("Candidate SKUs", f"=SUM({rng('candidate')})", COUNT),
        ("Share of SKUs", f"=B4/COUNTA({rng('item')})", PCT),
        ("Margin at risk ($)", f"=SUMIFS({rng('margin')},{rng('candidate')},1)", MONEY),
        ("Share of portfolio margin", f"=B6/SUM({rng('margin')})", PCT2),
        ("Order lines on candidates", f"=SUMIFS({rng('lines')},{rng('candidate')},1)", COUNT),
        ("Share of order lines", f"=B8/SUM({rng('lines')})", PCT2),
        ("Net margin lost after substitution ($)", "=B6*(1-substitution_rate)", MONEY),
        ("Break-even carrying cost per SKU per year ($)", "=IF(B4>0,B10/B4,0)", MONEY),
    ]
    _header(ws, 3, ["Measure", "Value"])
    for i, (label, formula, fmt) in enumerate(rows, start=4):
        ws.cell(i, 1, label)
        ws.cell(i, 2, formula).number_format = fmt

    # Sensitivity: net margin lost by store threshold (rows) and substitution rate (columns).
    store_thresholds = sorted({5, config.analysis.long_tail_max_stores, 20})
    rates = list(config.analysis.substitution_rates)
    top = 14
    ws.cell(top - 1, 1, "Net margin lost ($) by store threshold and substitution rate").font = Font(
        name=FONT, bold=True
    )
    _header(ws, top, ["Max stores ordering", *[f"{rate:.0%} substitution" for rate in rates]])
    rate_row = top + 1
    ws.cell(rate_row, 1, "Substitution rate")
    for j, rate in enumerate(rates, start=2):
        cell = ws.cell(rate_row, j, rate)
        cell.font = Font(name=FONT, color=BLUE)
        cell.number_format = PCT
    for i, threshold in enumerate(store_thresholds, start=rate_row + 1):
        ws.cell(i, 1, threshold).font = Font(name=FONT, color=BLUE)
        for j in range(2, 2 + len(rates)):
            rate_ref = f"{get_column_letter(j)}${rate_row}"
            ws.cell(
                i,
                j,
                f'=SUMPRODUCT(({rng("abc")}="C")*({rng("stores")}<=$A{i})'
                f"*({rng('weeks')}<=tail_max_weeks)*({rng('group')}<>tail_excluded_group)"
                f"*({rng('one_off')}=0)*{rng('margin')})*(1-{rate_ref})",
            ).number_format = MONEY
    _widths(ws, [46, 18, 18, 18, 18])
    _font_all(ws)


def _reorder_sheet(wb: Workbook, policy: pd.DataFrame) -> int:
    ws = wb.create_sheet("Reorder_Policy")
    _title(
        ws,
        "Reorder points for the top class-A SKUs",
        "Weekly demand statistics are pipeline output (blue). Safety stock and reorder points "
        "recalculate from the lead time and service level on Inputs.",
    )
    ws.cell(3, 1, "z for the service level")
    ws.cell(3, 2, "=NORMSINV(service_level)").number_format = "0.000"
    headers = [
        "Rank",
        "Item",
        "Description",
        "Size (ml)",
        "Category group",
        "Mean weekly bottles",
        "SD weekly bottles",
        "Unit cost ($)",
        "Safety stock (bottles)",
        "Reorder point (bottles)",
        "Safety stock value ($)",
    ]
    _header(ws, 5, headers)
    first = 6
    for offset, row in enumerate(rows(policy)):
        r = first + offset
        values = [
            int(row.margin_rank),
            str(row.item_number),
            row.item_description,
            _size(row.bottle_volume_ml),
            row.category_group,
            float(row.mean_weekly_bottles),
            float(row.sd_weekly_bottles),
            float(row.unit_cost),
        ]
        for c, v in enumerate(values, start=1):
            ws.cell(r, c, v).font = Font(name=FONT, color=BLUE)
        ws.cell(r, 9, f"=$B$3*G{r}*SQRT(lead_time_weeks)")
        ws.cell(r, 10, f"=F{r}*lead_time_weeks+I{r}")
        ws.cell(r, 11, f"=I{r}*H{r}")
        formats = {4: COUNT, 6: DECIMAL, 7: DECIMAL, 8: MONEY_CENTS, 9: COUNT, 10: COUNT, 11: MONEY}
        for col, fmt in formats.items():
            ws.cell(r, col).number_format = fmt
    last = first + len(policy) - 1
    ws.cell(last + 1, 10, "Total").font = Font(name=FONT, bold=True)
    ws.cell(last + 1, 11, f"=SUM(K{first}:K{last})").number_format = MONEY
    ws.freeze_panes = ws.cell(first, 3)
    _widths(ws, [7, 9, 40, 9, 24, 14, 14, 12, 14, 14, 16])
    _font_all(ws)
    return last + 1


def _forecast_sheet(wb: Workbook, result: BuildResult) -> dict[str, str]:
    ws = wb.create_sheet("Forecast")
    _title(
        ws,
        "Monthly net sales: backtest and forecast (all categories)",
        "Actuals and ETS forecasts are pipeline output (blue). The seasonal-naive forecast and "
        "every error measure are formulas.",
    )
    monthly = result.tables["monthly_category_sales"]
    total = monthly[monthly["category_group"] == "All categories"].sort_values("month_start")
    backtest = result.forecast.backtest
    bt = backtest[backtest["category_group"] == "All categories"].set_index("month_start")
    headers = [
        "Month",
        "Actual ($)",
        "Seasonal naive ($)",
        "ETS backtest ($)",
        "In backtest",
        "|Error| naive ($)",
        "|Error| ETS ($)",
    ]
    _header(ws, 4, headers)
    first = 5
    for offset, row in enumerate(rows(total)):
        r = first + offset
        month = pd.Timestamp(row.month_start)
        ws.cell(r, 1, month.to_pydatetime()).number_format = "mmm yyyy"
        ws.cell(r, 2, float(row.net_sales)).font = Font(name=FONT, color=BLUE)
        if offset >= 12:
            ws.cell(r, 3, f"=B{r - 12}")
        in_backtest = month in bt.index
        ws.cell(r, 5, 1 if in_backtest else 0)
        if in_backtest:
            ws.cell(r, 4, float(bt.loc[month, "ets"])).font = Font(name=FONT, color=BLUE)
            ws.cell(r, 6, f"=ABS(B{r}-C{r})")
            ws.cell(r, 7, f"=ABS(B{r}-D{r})")
        for col in (2, 3, 4, 6, 7):
            ws.cell(r, col).number_format = MONEY
    last = first + len(total) - 1

    summary = last + 2
    ws.cell(summary, 1, "Backtest WAPE, seasonal naive").font = Font(name=FONT, bold=True)
    ws.cell(summary, 2, f"=SUM(F{first}:F{last})/SUMIFS(B{first}:B{last},E{first}:E{last},1)")
    ws.cell(summary + 1, 1, "Backtest WAPE, ETS").font = Font(name=FONT, bold=True)
    ws.cell(summary + 1, 2, f"=SUM(G{first}:G{last})/SUMIFS(B{first}:B{last},E{first}:E{last},1)")
    for r in (summary, summary + 1):
        ws.cell(r, 2).number_format = PCT2

    future = result.forecast.future
    ahead = future[future["category_group"] == "All categories"].sort_values("month_start")
    head = summary + 3
    ws.cell(head - 1, 1, "Forecast (champion model)").font = Font(name=FONT, bold=True)
    _header(ws, head, ["Month", "Forecast ($)", "Lower 80% ($)", "Upper 80% ($)", "Model"])
    for offset, row in enumerate(rows(ahead)):
        r = head + 1 + offset
        ws.cell(r, 1, pd.Timestamp(row.month_start).to_pydatetime()).number_format = "mmm yyyy"
        for c, v in ((2, row.forecast), (3, row.lower), (4, row.upper)):
            cell = ws.cell(r, c, float(v))
            cell.font = Font(name=FONT, color=BLUE)
            cell.number_format = MONEY
        ws.cell(r, 5, f"{row.model} ({row.spec})")
    ws.freeze_panes = ws.cell(first, 2)
    _widths(ws, [12, 16, 18, 16, 11, 16, 16])
    _font_all(ws)
    return {"wape_naive": f"Forecast!$B${summary}", "wape_ets": f"Forecast!$B${summary + 1}"}


def _pvm_sheet(wb: Workbook, pvm: pd.DataFrame) -> None:
    ws = wb.create_sheet("Price_Volume_Mix")
    _title(ws, "Price-volume-mix bridge", "Prior trailing year to current trailing year.")
    _header(ws, 3, ["Step", "Amount ($)"])
    for i, row in enumerate(rows(pvm.sort_values("step_order")), start=4):
        ws.cell(i, 1, row.step)
        cell = ws.cell(i, 2, float(row.amount))
        cell.font = Font(name=FONT, color=BLUE)
        cell.number_format = MONEY
    last = 3 + len(pvm)
    ws.cell(last + 2, 1, "Bridge closes (prior + effects - current)").font = Font(
        name=FONT, bold=True
    )
    ws.cell(last + 2, 2, f"=B4+SUM(B5:B{last - 1})-B{last}").number_format = MONEY_CENTS
    _widths(ws, [44, 18])
    _font_all(ws)


def _quality_sheet(wb: Workbook, dq: pd.DataFrame) -> None:
    ws = wb.create_sheet("Data_Quality")
    _title(ws, "Data-quality rules", "Pipeline output from sql/06_data_quality.sql.")
    headers = [
        "Rule",
        "Dimension",
        "Check",
        "Lines checked",
        "Lines failing",
        "Share",
        "Dollars involved ($)",
        "Severity",
        "Status",
        "Treatment",
    ]
    _header(ws, 3, headers)
    for i, row in enumerate(rows(dq), start=4):
        values = [
            row.rule_id,
            row.dimension,
            row.rule_name,
            int(row.rows_checked),
            int(row.rows_failed),
            float(row.share_failed or 0),
            float(row.dollars_affected),
            row.severity,
            row.status,
            row.treatment,
        ]
        for c, v in enumerate(values, start=1):
            cell = ws.cell(i, c, v)
            cell.font = Font(name=FONT, color=BLUE)
            cell.alignment = Alignment(vertical="top", wrap_text=c in (3, 10))
        ws.cell(i, 4).number_format = COUNT
        ws.cell(i, 5).number_format = COUNT
        ws.cell(i, 6).number_format = PCT2
        ws.cell(i, 7).number_format = MONEY
    ws.freeze_panes = "B4"
    _widths(ws, [7, 13, 44, 14, 13, 9, 16, 9, 8, 70])
    _font_all(ws)


def _checks_sheet(
    wb: Workbook,
    metrics: dict[str, Any],
    sku_last: int,
    policy_total_row: int,
    forecast_cells: dict[str, str],
    config: Config,
) -> None:
    ws = wb.create_sheet("Checks")
    first = SKU_HEADER_ROW + 1
    a, r = config.analysis, config.replenishment
    middle_rate = sorted(a.substitution_rates)[len(a.substitution_rates) // 2]
    _title(
        ws,
        "Checks: workbook formulas against the SQL pipeline",
        "Comparison checks apply at the default inputs. After you change an input they show "
        "'Inputs changed' instead of a result.",
    )
    ws.cell(3, 1, "Inputs at pipeline defaults?")
    ws.cell(
        3,
        2,
        f"=AND(abc_a_share={a.abc_a_share},abc_b_share={a.abc_b_share},"
        f"tail_max_stores={a.long_tail_max_stores},tail_max_weeks={a.long_tail_max_weeks},"
        f"substitution_rate={middle_rate},lead_time_weeks={r.lead_time_weeks},"
        f"service_level={r.service_level})",
    )
    _header(ws, 5, ["Check", "Workbook", "Pipeline (metrics.json)", "Tolerance", "Result"])

    def sku(key: str) -> str:
        col = SKU[key]
        return f"SKU_Data!${col}${first}:${col}${sku_last}"

    tail = metrics["long_tail"]
    mid = next(s for s in tail["scenarios"] if s["substitution_rate"] == middle_rate)
    checks = [
        (
            "Trailing-year net sales ($)",
            f"=SUM({sku('sales')})",
            metrics["ttm"]["net_sales"],
            1,
            MONEY,
        ),
        (
            "Trailing-year gross margin ($)",
            f"=SUM({sku('margin')})",
            metrics["ttm"]["gross_margin"],
            1,
            MONEY,
        ),
        ("Class-A SKUs", "=Pareto!B4", metrics["abc"]["A"]["skus"], 0, COUNT),
        ("Class-A share of margin", "=Pareto!E4", metrics["abc"]["A"]["margin_share"], 0.0001, PCT),
        ("Delisting candidates", "=Rationalization!B4", tail["candidate_skus"], 0, COUNT),
        ("Margin at risk ($)", "=Rationalization!B6", tail["margin_at_risk"], 1, MONEY),
        (
            "Net margin lost at the default substitution rate ($)",
            "=Rationalization!B10",
            mid["net_margin_lost"],
            1,
            MONEY,
        ),
        (
            "Safety stock value, top SKUs ($)",
            f"=Reorder_Policy!K{policy_total_row}",
            metrics["replenishment"]["safety_stock_value"],
            1,
            MONEY,
        ),
        (
            "Backtest WAPE, seasonal naive",
            f"={forecast_cells['wape_naive']}",
            metrics["forecast"]["total_wape_naive"],
            0.0001,
            PCT2,
        ),
        (
            "Backtest WAPE, ETS",
            f"={forecast_cells['wape_ets']}",
            metrics["forecast"]["total_wape_ets"],
            0.0001,
            PCT2,
        ),
    ]
    row = 6
    for label, formula, expected, tolerance, fmt in checks:
        ws.cell(row, 1, label)
        ws.cell(row, 2, formula).number_format = fmt
        exp = ws.cell(row, 3, float(expected))
        exp.font = Font(name=FONT, color=BLUE)
        exp.number_format = fmt
        ws.cell(row, 4, tolerance)
        ws.cell(
            row,
            5,
            f'=IF($B$3,IF(ABS(B{row}-C{row})<=D{row},"OK","MISMATCH"),"Inputs changed")',
        )
        row += 1
    ws.cell(row, 1, "Price-volume-mix bridge closes")
    bridge = wb["Price_Volume_Mix"]
    bridge_row = max(c.row for c in bridge["B"] if c.value is not None)
    ws.cell(row, 2, f"=Price_Volume_Mix!B{bridge_row}").number_format = MONEY_CENTS
    ws.cell(row, 3, 0)
    ws.cell(row, 4, 1)
    ws.cell(row, 5, f'=IF(ABS(B{row}-C{row})<=D{row},"OK","MISMATCH")')
    row += 2
    ws.cell(row, 1, "Overall").font = Font(name=FONT, bold=True)
    ws.cell(
        row,
        2,
        f'=IF(COUNTIF(E6:E{row - 2},"MISMATCH")=0,"ALL CHECKS PASS","CHECK FAILED")',
    ).font = Font(name=FONT, bold=True)
    _widths(ws, [52, 20, 24, 11, 16])
    _font_all(ws)


def _cover_sheet(wb: Workbook, ws: Worksheet, metrics: dict[str, Any], config: Config) -> None:
    ws["A1"] = "Retail Sales, Margin & Replenishment Review: decision model"
    ws["A1"].font = Font(name=FONT, size=14, bold=True)
    lines = [
        f"Data: Iowa wholesale spirits orders, {metrics['data_from']} to {metrics['data_through']}"
        f". Trailing window: {metrics['ttm_label']}.",
        f"Source: {config.source.publisher}. Licence: {config.source.licence} "
        f"({config.source.licence_url}).",
        "Independent analysis; not affiliated with the State of Iowa.",
        "",
        "How to use it",
        "1. Change the yellow cells on Inputs (cut-offs, substitution rate, lead time, "
        "service level).",
        "2. Read the results on Pareto, Rationalization and Reorder_Policy.",
        "3. Checks compares the workbook with the SQL pipeline; at the defaults it reads "
        "ALL CHECKS PASS.",
        "",
        "Colour legend",
        "Blue text: input or pipeline value  |  Black: formula  |  "
        "Green: link to another sheet  |  Yellow fill: key assumption",
        "",
        "Sheets",
        "Inputs: every assumption, by name  |  SKU_Data: SKU scorecard with ABC formulas  |  "
        "Pareto: concentration",
        "Rationalization: delisting scenario and sensitivity  |  Reorder_Policy: safety stock  |  "
        "Forecast: backtest and next months",
        "Price_Volume_Mix: year-over-year bridge  |  Data_Quality: audit results  |  Checks",
        "",
        "Overall check status:",
    ]
    for i, text in enumerate(lines, start=3):
        ws.cell(i, 1, text)
        if text in {"How to use it", "Colour legend", "Sheets"}:
            ws.cell(i, 1).font = Font(name=FONT, bold=True)
    status_row = 3 + len(lines) - 1
    checks = wb["Checks"]
    overall_row = max(c.row for c in checks["B"] if c.value is not None)
    link = ws.cell(status_row, 2, f"=Checks!B{overall_row}")
    link.font = Font(name=FONT, color=GREEN, bold=True)
    _widths(ws, [110, 24])
    _font_all(ws)


# ----------------------------------------------------------------------------- helpers
def _col(letter: str) -> int:
    return column_index_from_string(letter)


def _title(ws: Worksheet, title: str, subtitle: str) -> None:
    ws["A1"] = title
    ws["A1"].font = Font(name=FONT, size=13, bold=True)
    ws["A2"] = subtitle
    ws["A2"].font = Font(name=FONT, italic=True, color="666666")


def _header(ws: Worksheet, row: int, labels: list[str]) -> None:
    for c, label in enumerate(labels, start=1):
        cell = ws.cell(row, c, label)
        cell.font = Font(name=FONT, bold=True)
        cell.fill = HEADER_FILL
        cell.border = Border(bottom=THIN)
        cell.alignment = Alignment(wrap_text=True, vertical="bottom")


def _widths(ws: Worksheet, widths: list[int]) -> None:
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width


def _font_all(ws: Worksheet) -> None:
    """Apply Arial everywhere, keeping colours; formulas that read another sheet turn green."""
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None:
                continue
            current = cell.font
            color = current.color
            if isinstance(cell.value, str) and cell.value.startswith("=") and "!" in cell.value:
                color = GREEN
            cell.font = Font(
                name=FONT,
                size=current.size or 10,
                bold=current.bold,
                italic=current.italic,
                color=color,
            )
