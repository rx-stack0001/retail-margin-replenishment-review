# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/).

## [1.0.0] - 2026-12-02

First public release.

### Added

- `retail-review` command with `fetch`, `build`, `outputs`, `demo`, `export-powerbi` and
  `check-workbook`.
- Downloads from Iowa Data Hub with retries, SHA-256 checksums, safe unpacking and a manifest.
- Data contract that maps both of Iowa's column schemas to one canonical set.
- Thirteen DuckDB SQL files: staging, exact de-duplication, monthly field health, a star schema,
  a 21-rule audit with control totals, a SKU scorecard with ABC classes, long-tail candidates,
  order volatility, demand series, a price-volume-mix bridge and key accounts.
- Statistical detection of source incidents (rounded prices, truncated liters, reused invoice ids).
- Forecasts scored by rolling-origin backtests against a seasonal-naive baseline, with empirical
  intervals.
- Safety stock and reorder points for the top class-A SKUs.
- `reports/metrics.json` as the single source for the memo, audit report, README results, Excel
  checks and HTML report.
- Excel decision model with named inputs, live formulas and a Checks sheet.
- Static HTML report with accessible SVG charts, light and dark themes, deployed to GitHub Pages.
- Parquet export, DAX measures and a theme for Power BI.
- Synthetic data generator with every real defect planted, used by the demo and the tests.
- Tests (pytest and Hypothesis), Ruff, SQLFluff, strict mypy, pre-commit, CI on Python 3.11 to
  3.13, LibreOffice recalculation in CI, actionlint and zizmor.
