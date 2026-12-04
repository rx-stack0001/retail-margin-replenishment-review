# Contributing

Thanks for taking a look. Issues and pull requests are welcome, especially new data-quality rules
for defects in the source files.

## Set up

You need [uv](https://docs.astral.sh/uv/). It installs the pinned Python and every dependency.

```bash
uv sync                        # project + dev tools, exactly as locked in uv.lock
uv run pre-commit install      # run the same checks before every commit
uv run retail-review demo      # check that everything works, on synthetic data
```

To work with the real data: `uv run retail-review fetch` (about 2.4 GB) and then
`uv run retail-review build`.

## Checks

Run these before opening a pull request; CI runs the same ones.

```bash
uv run pytest                          # tests, with a 90% coverage floor
uv run pytest -m libreoffice           # recalculates the Excel model (needs LibreOffice)
uv run ruff check . && uv run ruff format --check .
uv run sqlfluff lint sql/
uv run mypy
```

## Conventions

- **SQL** lives in numbered files under `sql/`. Start each file with a comment block giving its
  purpose, inputs and outputs. Read parameters with `getvariable()`; never format values into SQL
  strings. Use lower-case function names and upper-case keywords (SQLFluff enforces both).
- **Numbers in documents** come from `reports/metrics.json` through the templates in
  `src/retail_review/templates/`. Do not type a figure into a template or the README.
- **A new data-quality rule** needs three things: the rule in `sql/06_data_quality.sql` with a
  treatment, a planted example in `synthetic.py`, and a test that the rule finds exactly what was
  planted.
- **Assumptions** (thresholds, rates, lead times) go in `config/pipeline.toml` with a comment, and
  on the Excel model's Inputs sheet if a reviewer should be able to change them.
- **Commits**: one logical change per commit, with a message in the imperative mood
  ("Add a rule for ...").
- Update `CHANGELOG.md` for any change a user would notice.

## Data

Never commit raw data, the DuckDB warehouse or exports; `.gitignore` and a pre-commit hook block
them. The data is published by the State of Iowa under CC BY 4.0; keep the attribution in the
outputs.
