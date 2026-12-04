# Architecture

## Pipeline stages

| Stage | Code | What happens | Fails the build when |
|---|---|---|---|
| Fetch | `fetch.py` | Streams each yearly ZIP over HTTPS with retries, hashes it (SHA-256), unpacks the CSV parts safely and writes `data/raw/manifest.json`. | a download fails after retries, or an archive has an unsafe path |
| Load | `warehouse.py`, `schema.py` | Reads every part as text into DuckDB and maps headers to 23 canonical columns. | a required column is missing, or parts disagree on headers |
| Stage | `sql/01` | Types and trims values, fingerprints each line, flags returns and parse errors. | staged rows ≠ loaded rows |
| De-duplicate | `sql/02` | Keeps one copy of each exact duplicate; records duplicates by file. | distinct + duplicates ≠ staged |
| Field health | `sql/03` | Scores price, volume and id fields month by month; measures the markup. | |
| Windows | `windows.py` | Derives the trailing and prior windows from the data's last complete month. | the data holds no complete month |
| Model | `sql/04`, `sql/05` | Builds five type-1 dimensions and the fact table with cost and margin. | |
| Audit | `sql/06`, `sql/07` | Runs 21 rules and yearly control totals. | DQ03, DQ04 or DQ21 fails; the fact table does not tie |
| Analyse | `sql/08`-`sql/13` | SKU scorecard and ABC, long tail, volatility, demand series, price-volume-mix, key accounts. | the bridge does not close |
| Forecast | `forecasting.py` | Rolling-origin backtests, champion selection, forecasts with empirical bands. | no series can be forecast |
| Policy | `replenishment.py` | Safety stock and reorder points for the top class-A SKUs. | |
| Publish | `metrics.py`, `outputs.py` | Writes `metrics.json` and every document, the workbook and the site. | a template references a missing metric |

`pipeline.build()` runs the stages; `pipeline.load_result()` rebuilds the in-memory result from an
existing warehouse in a few seconds, which is what `retail-review outputs` and `export-powerbi` use.

## Data model

Raw and staged lines are temporary tables, so the saved warehouse holds only the modelled layer and
the analysis tables (about 600 MB for 2023-2026).

```mermaid
erDiagram
    fact_order_lines }o--|| dim_date : "order_date = calendar_date"
    fact_order_lines }o--|| dim_item : item_number
    fact_order_lines }o--|| dim_store : store_number
    fact_order_lines }o--|| dim_category : category_code
    fact_order_lines }o--|| dim_vendor : vendor_number
    dim_item }o--|| dim_category : category_code
    dim_item }o--|| dim_vendor : vendor_number

    fact_order_lines {
        varchar order_line_key "MD5 of all raw fields"
        date order_date
        varchar store_number
        varchar item_number
        int bottles
        decimal net_sales
        double cost_of_goods
        double gross_margin
        varchar cost_basis "reported or imputed"
        bool is_return
        bool is_split_case
    }
    dim_store {
        varchar store_number
        varchar store_name "latest name"
        varchar chain "from seeds/chains.csv"
        varchar county_name
    }
    dim_item {
        varchar item_number
        varchar item_description
        int bottle_volume_ml
        int pack
    }
    dim_category {
        varchar category_code
        varchar category_name
        varchar category_group "from seeds/category_groups.csv"
    }
```

Dimensions keep the latest value of each attribute (type 1). Items that change category, stores
that change name and categories that are renamed are counted by audit rules DQ16 to DQ18. Full
column lists are in the [data dictionary](data_dictionary.md).

## Outputs

```text
reports/
├── metrics.json                              every headline number (single source of truth)
├── memo.md                                   recommendations for a category and supply director
├── data_quality_report.md                    all 21 rules, duplicates by file, field health
├── retail_margin_replenishment_model.xlsx    the decision model (formulas + checks)
└── tables/*.csv                              every table behind the charts
site/                                         the HTML report (built in CI, not committed)
exports/powerbi/                              Parquet star schema (not committed)
```

## Continuous integration

| Workflow | Trigger | Jobs |
|---|---|---|
| `ci.yml` | push to main, pull requests | lint (Ruff, SQLFluff, mypy, actionlint, zizmor) · tests on Python 3.11-3.13 with coverage · workbook recalculation in LibreOffice · demo build uploaded as an artifact |
| `pages.yml` | monthly schedule, manual | fetch the real extracts, build, deploy the site to GitHub Pages |

Both workflows use read-only permissions by default; only the Pages deploy job gets `pages: write`
and `id-token: write`. Actions are pinned to commit SHAs and kept current by Dependabot.
