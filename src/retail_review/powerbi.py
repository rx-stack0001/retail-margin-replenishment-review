"""Export the star schema and the analysis tables for Power BI (or any BI tool that reads Parquet).

The fact table drops the two high-cardinality text keys (the line hash and the invoice id): a BI
model does not need them, and they would make up most of its memory. Everything else is exported
as typed Parquet, which Power BI Desktop reads with Get Data > Parquet.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from retail_review.pipeline import BuildResult
from retail_review.warehouse import Warehouse

log = logging.getLogger(__name__)

FACT_COLUMNS = (
    "order_date",
    "store_number",
    "item_number",
    "category_code",
    "vendor_number",
    "pack",
    "bottle_volume_ml",
    "bottles",
    "net_sales",
    "cost_of_goods",
    "gross_margin",
    "volume_liters",
    "is_return",
    "is_split_case",
    "cost_basis",
)
DIMENSIONS = ("dim_date", "dim_item", "dim_store", "dim_category", "dim_vendor")
ANALYSIS_TABLES = (
    "sku_performance",
    "long_tail_candidates",
    "dq_results",
    "monthly_category_sales",
    "price_volume_mix",
    "key_accounts",
    "category_volatility",
)
RELATIONSHIPS = (
    ("fact_order_lines", "order_date", "dim_date", "calendar_date"),
    ("fact_order_lines", "item_number", "dim_item", "item_number"),
    ("fact_order_lines", "store_number", "dim_store", "store_number"),
    ("fact_order_lines", "category_code", "dim_category", "category_code"),
    ("fact_order_lines", "vendor_number", "dim_vendor", "vendor_number"),
)


@dataclass(frozen=True)
class ExportedTable:
    name: str
    path: Path
    rows: int


def export(warehouse_path: Path, result: BuildResult, out_dir: Path) -> list[ExportedTable]:
    """Write the model tables to ``out_dir`` as Parquet plus a manifest describing them."""
    out_dir.mkdir(parents=True, exist_ok=True)
    exported: list[ExportedTable] = []
    with Warehouse(warehouse_path) as wh:
        columns = ", ".join(FACT_COLUMNS)
        wh.con.execute(
            f"CREATE OR REPLACE TEMP VIEW powerbi_fact AS SELECT {columns} FROM fact_order_lines"
        )
        fact_path = out_dir / "fact_order_lines.parquet"
        wh.con.execute(
            f"COPY powerbi_fact TO '{_escape(fact_path)}' (FORMAT parquet, COMPRESSION zstd)"
        )
        exported.append(
            ExportedTable(
                "fact_order_lines", fact_path, int(wh.scalar("SELECT count(*) FROM powerbi_fact"))
            )
        )
        for name in (*DIMENSIONS, *ANALYSIS_TABLES):
            path = out_dir / f"{name}.parquet"
            wh.export_parquet(name, path)
            exported.append(
                ExportedTable(name, path, int(wh.scalar(f"SELECT count(*) FROM {name}")))
            )

    for name, frame in (
        ("forecast_next_months", result.forecast.future),
        ("forecast_accuracy", result.forecast.accuracy),
        ("reorder_policy", result.reorder_policy),
    ):
        path = out_dir / f"{name}.parquet"
        frame.to_parquet(path, index=False)
        exported.append(ExportedTable(name, path, len(frame)))

    manifest = {
        "description": "Star schema and analysis tables from retail-review. Load the folder in "
        "Power BI Desktop with Get Data > Parquet, then create the relationships listed here.",
        "tables": [{"name": t.name, "file": t.path.name, "rows": t.rows} for t in exported],
        "relationships": [
            {"from": f"{a}[{b}]", "to": f"{c}[{d}]", "cardinality": "many-to-one"}
            for a, b, c, d in RELATIONSHIPS
        ],
        "date_table": "dim_date[calendar_date]",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for t in exported:
        log.info("Power BI export %-24s %10s rows", t.name, f"{t.rows:,}")
    return exported


def _escape(path: Path) -> str:
    return str(path).replace("'", "''")
