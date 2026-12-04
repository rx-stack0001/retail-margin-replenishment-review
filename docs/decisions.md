# Design decisions

Short records of the choices that shape this project: the context, the decision and what it costs.

## 1. DuckDB as the warehouse

**Context.** About 11 million raw lines (2.4 GB of zipped CSV) for 2023-2026. Analysts usually
reach for a cloud warehouse or Postgres.
**Decision.** DuckDB, embedded in the Python process.
**Why.** It reads the CSV parts directly, runs a full build in about two minutes on a small
machine, and needs no server, account or credentials, so anyone can reproduce the work with one
command. The free BigQuery sandbox would also work, but it expires tables after 60 days and does
not allow DML, which makes a repeatable pipeline awkward.
**Cost.** No concurrent users or access control; not needed for a single-analyst project.

## 2. Numbered SQL files, parameters as DuckDB variables

**Decision.** The transformation logic lives in `sql/01_...` to `sql/13_...`, run in order. Each file
starts with its purpose, inputs and outputs. Parameters come from `config/pipeline.toml` through
`SET VARIABLE` and `getvariable()`, never by string formatting.
**Why.** Reviewers can read the SQL without reading Python; SQLFluff can lint it; there is no SQL
injection surface; and the same files run against any data in the right shape.
**Cost.** No dependency graph or incremental builds (dbt would add those). At this size a full
rebuild is fast enough.

## 3. Treat the published files as untrusted input

**Context.** Profiling found exact duplicate lines that inflate peak months, blank prices for two
and a half years, a three-month rounding incident, and an id column that changed meaning.
**Decision.** A 21-rule audit runs on every build. Three rules form a data contract that stops the
build. Incidents are detected statistically per month rather than listed by hand.
**Why.** Analysis built on a naive sum would overstate sales. Detecting incidents from the data
means the pipeline adapts if Iowa republishes or the incident recurs.
**Cost.** A real month in which most prices are whole dollars would be misread as an incident. The
threshold (90%) is far above anything seen in healthy months.

## 4. Remove exact duplicates only

**Decision.** A line is a duplicate only if all 23 fields match another line. Near-duplicates are
kept.
**Why.** From September 2025 an invoice id covers a whole invoice, so the source has no line key.
Exact matching is the only rule that cannot remove a genuine line by mistake, except two genuinely
identical lines on one invoice, which the data cannot tell apart from a repeat. The audit reports
those within-file repeats separately; they are a tiny share of the total.

## 5. Measure margin on the trailing year, impute where needed

**Context.** Cost and retail price are blank before July 2025 and rounded in the incident months.
**Decision.** Margin analysis uses the trailing twelve complete months. Where prices are missing
or rounded, cost = net sales ÷ (1 + observed markup).
**Why.** Iowa sets one price for all licensees at a statutory markup, and the observed markup is
50% on almost every healthy line, so the imputation is close to exact. The report states the share
of margin that is imputed.

## 6. Build the delisting case on carrying cost, not margin rate

**Context.** With a uniform markup, every SKU earns the same margin rate, so a "low-margin SKU"
argument does not exist here.
**Decision.** Rank SKUs by margin dollars, then judge the long tail by the break-even carrying
cost per SKU under substitution scenarios. One-off single-barrel picks and gift packs are excluded
because they are slow by design.
**Why.** It turns an analysis into a decision rule a manager can apply once the warehouse team
supplies the carrying cost.

## 7. A forecast must beat a naive baseline

**Decision.** Rolling-origin backtests (3 folds × 4 months) compare ETS with seasonal naive; the
winner sets the plan, per category group. Intervals come from backtest errors.
**Why.** A single holdout can flatter a model, and many business forecasts never check against
"same month last year". When the baseline wins, which it does for the total on the real data, the
report says so.
**Cost.** ETS is refit 15+ times per series, which takes a few seconds; acceptable at monthly grain.

## 8. One source of numbers

**Decision.** `metrics.py` writes `reports/metrics.json`. The memo, audit, README block, workbook
checks and HTML report are all rendered from it with Jinja templates that use `StrictUndefined`.
**Why.** No number is typed by hand, so none can go stale or contradict another document. A missing
metric fails the build instead of printing a blank.

## 9. An Excel model with formulas, cross-checked

**Decision.** The workbook uses live formulas driven by named input cells, standard colour coding,
and only functions that Excel 2007+ and LibreOffice both evaluate. A Checks sheet compares the
workbook's results with the pipeline's. CI recalculates the workbook in headless LibreOffice.
**Why.** Hiring managers for analyst roles use Excel. A model they can change, which provably
agrees with the SQL, shows both skills at once.

## 10. A static HTML report instead of a hosted dashboard

**Decision.** Plain SVG charts written in Python, one small script for tooltips, no external
libraries, deployed to GitHub Pages by a monthly workflow.
**Why.** Anyone can open it with no login, it cannot break when a library changes, and a strict
Content-Security-Policy is possible. Colours come from a palette validated for colour-blind
readers; each chart has a table view and keyboard access.
**Cost.** Less interactive than a BI tool, so the Parquet export and DAX measures for Power BI are
provided as well.

## 11. Synthetic data with planted defects

**Decision.** `synthetic.py` generates data in the Data Hub schema with every real defect planted
and counted.
**Why.** The test suite and CI run in seconds without downloading 2.4 GB, and the tests can assert
exact results (the audit must remove exactly as many duplicate lines as were planted, and flag
exactly the planted incident months), which is a stronger check than "the pipeline ran".

## 12. Tooling

**Decision.** uv with a lockfile, Ruff, SQLFluff, strict mypy, pytest with Hypothesis property tests,
pre-commit, GitHub Actions with least-privilege permissions, actions pinned to commit SHAs, and
actionlint plus zizmor for the workflows.
**Why.** Reproducible installs, fast feedback, and supply-chain hygiene that matches current
practice.
