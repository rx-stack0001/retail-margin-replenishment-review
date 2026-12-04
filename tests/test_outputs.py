"""Documents, workbook, site and Power BI export, all built from the synthetic run."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from retail_review import documents, outputs, powerbi, site
from retail_review.excel_model import SKU, SKU_HEADER_ROW
from tests.conftest import Built


# ----------------------------------------------------------------------------- documents
def test_metrics_json_round_trips(written: outputs.WrittenOutputs, built: Built) -> None:
    data = json.loads(written.metrics.read_text(encoding="utf-8"))
    assert data["synthetic"] is True
    assert data["quality"]["duplicate_lines"] == built.summary.duplicate_rows


def test_documents_render_every_number_and_label_synthetic_data(
    written: outputs.WrittenOutputs, built: Built
) -> None:
    memo, quality = (p.read_text(encoding="utf-8") for p in written.documents)
    assert "Synthetic demo data" in memo
    assert "Synthetic demo data" in quality
    for text in (memo, quality):
        assert "{{" not in text and "{%" not in text
        assert "n/a" not in text
    for rule_id in built.result.tables["dq_results"]["rule_id"]:
        assert f"| {rule_id} |" in quality


def test_readme_block_is_replaced_between_markers(tmp_path: Path, built: Built) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(
        f"intro\n{documents.README_START}\nold\n{documents.README_END}\noutro\n", encoding="utf-8"
    )
    block = documents.render_readme_block(built.metrics)
    assert documents.update_readme(readme, block) is True
    assert documents.update_readme(readme, block) is False  # unchanged the second time
    text = readme.read_text(encoding="utf-8")
    assert text.startswith("intro\n") and text.endswith("outro\n")
    assert "old" not in text and "Wholesale net sales" in text


def test_readme_without_markers_is_an_error(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("no markers here", encoding="utf-8")
    with pytest.raises(ValueError, match="markers"):
        documents.update_readme(readme, "block")


def test_result_tables_are_written(written: outputs.WrittenOutputs) -> None:
    names = {p.stem for p in written.tables.glob("*.csv")}
    assert {"dq_results", "sku_performance", "forecast_accuracy", "reorder_policy"} <= names


# ----------------------------------------------------------------------------- workbook
def test_workbook_structure_and_conventions(written: outputs.WrittenOutputs, built: Built) -> None:
    assert written.workbook is not None
    wb = load_workbook(written.workbook)
    assert wb.sheetnames == [
        "Cover", "Inputs", "SKU_Data", "Pareto", "Rationalization", "Reorder_Policy",
        "Forecast", "Price_Volume_Mix", "Data_Quality", "Checks",
    ]  # fmt: skip
    assert {"abc_a_share", "service_level", "substitution_rate"} <= set(wb.defined_names)
    assert wb.calculation.fullCalcOnLoad is True

    inputs = wb["Inputs"]
    for row in range(4, 12):
        cell = inputs.cell(row, 2)
        assert cell.font.color.rgb.endswith("0000FF")  # blue: an input
        assert cell.fill.start_color.rgb.endswith("FFFF00")  # yellow: an assumption

    sku = wb["SKU_Data"]
    first = SKU_HEADER_ROW + 1
    assert sku.max_row - SKU_HEADER_ROW == len(built.result.tables["sku_performance"])
    assert str(sku[f"{SKU['abc']}{first}"].value).startswith("=IF(")
    assert "tail_max_stores" in str(sku[f"{SKU['candidate']}{first}"].value)
    fonts = {c.font.name for row in sku.iter_rows(max_row=50) for c in row if c.value is not None}
    assert fonts == {"Arial"}
    for name in ("XLOOKUP", "FILTER(", "SORT(", "UNIQUE("):  # LibreOffice cannot evaluate these
        assert not any(name in str(c.value) for ws in wb for r in ws.iter_rows() for c in r)


def test_checks_sheet_compares_against_the_metrics(
    written: outputs.WrittenOutputs, built: Built
) -> None:
    assert written.workbook is not None
    checks = load_workbook(written.workbook)["Checks"]
    expected = {
        row[0].value: row[2].value
        for row in checks.iter_rows(min_row=6)
        if row[0].value and row[2].value is not None
    }
    assert expected["Delisting candidates"] == built.metrics["long_tail"]["candidate_skus"]
    assert expected["Class-A SKUs"] == built.metrics["abc"]["A"]["skus"]


@pytest.mark.libreoffice
def test_workbook_recalculates_cleanly_in_libreoffice(written: outputs.WrittenOutputs) -> None:
    assert written.workbook is not None
    check = outputs.check_workbook(written.workbook)
    if check is None:
        pytest.skip("LibreOffice is not installed")
    assert check.formula_errors == 0
    assert check.overall == "ALL CHECKS PASS"


# ----------------------------------------------------------------------------- site
def test_site_has_every_section_and_download(written: outputs.WrittenOutputs) -> None:
    assert written.site_index is not None
    root = written.site_index.parent
    html = written.site_index.read_text(encoding="utf-8")
    for section in ("data-trust", "concentration", "long-tail", "bridge", "forecast",
                    "replenishment", "accounts"):  # fmt: skip
        assert f'id="{section}"' in html
    assert "Content-Security-Policy" in html
    assert "Synthetic demo data" in html
    assert "{{" not in html and "{%" not in html
    assert (root / "memo.html").exists() and (root / "data-quality.html").exists()
    assert (root / "data" / "index.html").exists()
    assert (root / "downloads" / outputs.WORKBOOK_NAME).exists()
    assert (root / ".nojekyll").exists()
    assert html.count('class="hover-zone"') >= 3


def test_site_escapes_text_from_the_data(built: Built, tmp_path: Path) -> None:
    evil = '<img src=x onerror="alert(1)">'
    tables = dict(built.result.tables)
    tail = tables["long_tail_candidates"].copy()
    tail.loc[tail.index[0], "item_description"] = evil
    tables["long_tail_candidates"] = tail
    result = dataclasses.replace(built.result, tables=tables)
    tables_dir = tmp_path / "tables"
    tables_dir.mkdir()
    index = site.build_site(
        result, built.metrics, built.config, tmp_path / "site",
        tables_dir=tables_dir, workbook=None,
    )  # fmt: skip
    html = index.read_text(encoding="utf-8")
    assert evil not in html
    assert "&lt;img src=x onerror=" in html


def test_site_refuses_to_copy_tables_into_themselves(built: Built, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="inside"):
        site.build_site(
            built.result, built.metrics, built.config, tmp_path / "site",
            tables_dir=tmp_path, workbook=None,
        )  # fmt: skip


def test_sensitivity_matches_the_long_tail_rule(built: Built) -> None:
    table = site.sensitivity(built.result.tables["sku_performance"], built.config)
    default = next(
        r for r in table["rows"] if r["threshold"] == built.config.analysis.long_tail_max_stores
    )
    at_zero = default["values"][table["rates"].index(0.0)]
    assert at_zero == pytest.approx(built.metrics["long_tail"]["margin_at_risk"])
    thresholds = [r["threshold"] for r in table["rows"]]
    assert thresholds == sorted(thresholds)


# ----------------------------------------------------------------------------- Power BI
def test_power_bi_export(built: Built, tmp_path: Path) -> None:
    exported = powerbi.export(built.config.paths.warehouse, built.result, tmp_path / "pbi")
    names = {t.name for t in exported}
    assert {"fact_order_lines", "dim_date", "dim_item", "sku_performance"} <= names
    fact = pd.read_parquet(tmp_path / "pbi" / "fact_order_lines.parquet")
    assert list(fact.columns) == list(powerbi.FACT_COLUMNS)
    assert len(fact) == built.metrics["quality"]["clean_lines"]
    manifest = json.loads((tmp_path / "pbi" / "manifest.json").read_text())
    assert manifest["date_table"] == "dim_date[calendar_date]"
    assert len(manifest["relationships"]) == len(powerbi.RELATIONSHIPS)


def test_no_cell_shows_a_missing_value(written: outputs.WrittenOutputs) -> None:
    assert written.site_index is not None
    text = written.site_index.read_text(encoding="utf-8")
    assert not re.search(r">\s*(nan|NaN|None|n/a)\s*<", text)
