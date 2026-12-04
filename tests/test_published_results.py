"""The committed results must be exactly what the templates render from reports/metrics.json.

These tests fail if anyone edits a number in the README or the memo by hand, or forgets to commit
a document after rebuilding.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from retail_review import documents

ROOT = Path(__file__).resolve().parents[1]
METRICS = ROOT / "reports" / "metrics.json"

pytestmark = pytest.mark.skipif(not METRICS.exists(), reason="no committed results yet")


@pytest.fixture(scope="module")
def published() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(METRICS.read_text(encoding="utf-8"))
    return data


def test_published_results_come_from_the_real_data(published: dict[str, Any]) -> None:
    assert published["synthetic"] is False
    assert published["quality"]["rules_total"] == 21


def test_readme_block_matches_metrics_json(published: dict[str, Any]) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    pattern = re.escape(documents.README_START) + r"\n(.*?)\n" + re.escape(documents.README_END)
    match = re.search(pattern, readme, re.DOTALL)
    assert match is not None, "README results markers are missing"
    assert match.group(1).strip() == documents.render_readme_block(published).strip()


def test_memo_matches_metrics_json(published: dict[str, Any]) -> None:
    memo = (ROOT / "reports" / "memo.md").read_text(encoding="utf-8")
    assert memo == documents.render_memo(published)
