"""Shared fixtures: one synthetic dataset, built once per test session."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from retail_review import metrics, outputs, pipeline, synthetic
from retail_review.config import Config, load_config

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Built:
    config: Config
    summary: synthetic.SyntheticSummary
    result: pipeline.BuildResult
    metrics: dict[str, Any]


@pytest.fixture(scope="session")
def config() -> Config:
    return load_config(ROOT / "config" / "pipeline.toml")


@pytest.fixture(scope="session")
def built(tmp_path_factory: pytest.TempPathFactory, config: Config) -> Built:
    """Generate the synthetic extract (defects planted) and run the whole pipeline on it."""
    base = tmp_path_factory.mktemp("synthetic")
    summary = synthetic.generate(base / "raw", config.paths.seeds_dir)
    cfg = config.with_paths(
        raw_dir=base / "raw",
        warehouse=base / "warehouse.duckdb",
        reports_dir=base / "reports",
        site_dir=base / "site",
        exports_dir=base / "exports",
    )
    result = pipeline.build(cfg)
    return Built(cfg, summary, result, metrics.collect(result, cfg))


@pytest.fixture(scope="session")
def written(built: Built) -> outputs.WrittenOutputs:
    """Every output (metrics, tables, documents, workbook, site) for the synthetic build."""
    return outputs.write_all(built.result, built.config, synthetic=True, update_readme=False)
