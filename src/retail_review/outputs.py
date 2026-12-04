"""Write every deliverable from one BuildResult: metrics, tables, memo, audit, workbook, site."""

from __future__ import annotations

import csv
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from retail_review import documents, excel_model, metrics, site
from retail_review.config import Config
from retail_review.pipeline import BuildResult

log = logging.getLogger(__name__)

WORKBOOK_NAME = "retail_margin_replenishment_model.xlsx"
FORMULA_ERRORS = ("#VALUE!", "#REF!", "#NAME?", "#DIV/0!", "#N/A", "#NUM!", "#NULL!", "Err:")
# LibreOffice "Text CSV" filter: comma, double quotes, UTF-8, start at row 1, every sheet (-1).
_CSV_FILTER = "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,false,false,false,-1"


@dataclass
class WrittenOutputs:
    metrics: Path
    tables: Path
    documents: list[Path] = field(default_factory=list)
    workbook: Path | None = None
    site_index: Path | None = None
    readme_updated: bool = False


@dataclass(frozen=True)
class WorkbookCheck:
    overall: str
    formula_errors: int

    @property
    def passed(self) -> bool:
        return self.overall == "ALL CHECKS PASS" and self.formula_errors == 0


def write_all(
    result: BuildResult,
    config: Config,
    *,
    synthetic: bool = False,
    update_readme: bool = True,
    workbook: bool = True,
    build_site: bool = True,
) -> WrittenOutputs:
    reports = config.paths.reports_dir
    data = metrics.collect(result, config)
    data["synthetic"] = synthetic
    metrics_path = reports / "metrics.json"
    metrics.write_json(data, metrics_path)
    tables_dir = reports / "tables"
    if tables_dir.exists():
        shutil.rmtree(tables_dir)
    metrics.write_tables(result, tables_dir)
    written = WrittenOutputs(metrics=metrics_path, tables=tables_dir)
    written.documents = documents.write_documents(data, result, reports)
    log.info(
        "Wrote %s, %s and %s CSV tables",
        metrics_path.name,
        ", ".join(p.name for p in written.documents),
        len(list(tables_dir.glob("*.csv"))),
    )

    if workbook:
        written.workbook = excel_model.build_workbook(result, data, config, reports / WORKBOOK_NAME)
        log.info("Wrote %s", written.workbook)
    if build_site:
        written.site_index = site.build_site(
            result,
            data,
            config,
            config.paths.site_dir,
            tables_dir=tables_dir,
            workbook=written.workbook,
            synthetic=synthetic,
        )
        log.info("Wrote the report site to %s", written.site_index.parent)
    if update_readme and not synthetic:
        readme = config.paths.root / "README.md"
        written.readme_updated = documents.update_readme(
            readme, documents.render_readme_block(data)
        )
        log.info("README results block %s", "updated" if written.readme_updated else "unchanged")
    return written


def check_workbook(path: Path, *, timeout: float = 300) -> WorkbookCheck | None:
    """Recalculate the workbook with headless LibreOffice and read its Checks sheet.

    Returns None when LibreOffice is not installed. Every sheet is exported to CSV, which forces
    every formula to be evaluated, so formula errors anywhere in the workbook are counted too.
    """
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        return None
    with tempfile.TemporaryDirectory(prefix="retail_review_lo_") as tmp:
        profile, out = Path(tmp) / "profile", Path(tmp) / "out"
        command = [
            soffice,
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--convert-to",
            _CSV_FILTER,
            "--outdir",
            str(out),
            str(path.resolve()),
        ]
        env = {**os.environ, "SAL_USE_VCLPLUGIN": "svp"}
        # Fixed argument list with an absolute executable path; no shell is involved.
        subprocess.run(command, check=True, capture_output=True, timeout=timeout, env=env)  # noqa: S603
        overall, errors = None, 0
        for sheet in sorted(out.glob("*.csv")):
            with sheet.open(newline="", encoding="utf-8") as handle:
                for row in csv.reader(handle):
                    errors += sum(1 for cell in row if cell.startswith(FORMULA_ERRORS))
                    if sheet.stem.endswith("-Checks") and row and row[0] == "Overall":
                        overall = row[1]
    if overall is None:
        raise RuntimeError(f"No Checks sheet with an Overall row in {path}")
    return WorkbookCheck(overall=overall, formula_errors=errors)
