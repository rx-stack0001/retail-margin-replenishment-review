## What changes

<!-- One or two sentences. Link the issue if there is one. -->

## Why

## Checks

- [ ] `uv run pytest` passes (and `uv run pytest -m libreoffice` if the workbook changed)
- [ ] `uv run ruff check .`, `uv run ruff format --check .`, `uv run sqlfluff lint sql/` and `uv run mypy` pass
- [ ] Numbers in documents come from `metrics.json`, not typed by hand
- [ ] New SQL files have a Purpose / Inputs / Outputs header
- [ ] `CHANGELOG.md` updated if the change is user-visible
