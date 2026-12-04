"""Markdown outputs rendered from metrics: the memo, the data-quality report, the README block."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import jinja2

from retail_review.formatting import FILTERS
from retail_review.frames import records
from retail_review.pipeline import BuildResult

README_START = "<!-- results:start -->"
README_END = "<!-- results:end -->"


def environment() -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.PackageLoader("retail_review", "templates"),
        autoescape=jinja2.select_autoescape(["html", "html.j2"]),
        undefined=jinja2.StrictUndefined,  # a missing metric fails loudly, never prints blank
        trim_blocks=False,
        keep_trailing_newline=True,
    )
    env.filters.update(FILTERS)
    env.filters["md"] = markdown_cell
    return env


def markdown_cell(value: Any) -> str:
    """Make a value safe inside a Markdown table cell."""
    return re.sub(r"\s+", " ", str(value)).replace("|", "\\|")


def render_memo(metrics: dict[str, Any]) -> str:
    return environment().get_template("memo.md.j2").render(m=metrics)


def render_quality_report(metrics: dict[str, Any], result: BuildResult) -> str:
    health = result.tables["field_health_by_month"]
    priced = health[health["priced_lines"] > 0]
    return (
        environment()
        .get_template("data_quality_report.md.j2")
        .render(
            m=metrics,
            dq=records(result.tables["dq_results"]),
            duplicates=records(result.tables["duplicate_lines_by_file"]),
            health=records(priced),
            totals=records(result.tables["control_totals"]),
        )
    )


def render_readme_block(metrics: dict[str, Any]) -> str:
    return environment().get_template("readme_results.md.j2").render(m=metrics)


def update_readme(readme: Path, block: str) -> bool:
    """Replace the text between the results markers. Returns True if the file changed."""
    text = readme.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(README_START) + r".*?" + re.escape(README_END), re.DOTALL)
    if not pattern.search(text):
        raise ValueError(f"{readme} has no {README_START} ... {README_END} markers")
    updated = pattern.sub(lambda _: f"{README_START}\n{block.strip()}\n{README_END}", text)
    if updated == text:
        return False
    readme.write_text(updated, encoding="utf-8")
    return True


def write_documents(metrics: dict[str, Any], result: BuildResult, reports_dir: Path) -> list[Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    memo = reports_dir / "memo.md"
    memo.write_text(render_memo(metrics), encoding="utf-8")
    quality = reports_dir / "data_quality_report.md"
    quality.write_text(render_quality_report(metrics, result), encoding="utf-8")
    return [memo, quality]
