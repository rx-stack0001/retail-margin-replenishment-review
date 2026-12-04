# Power BI model

The pipeline exports a star schema that Power BI Desktop (or Tableau, or any tool that reads
Parquet) can load directly. This folder holds the pieces that make the model match the report:
DAX measures and a colour theme.

> **Status: not yet verified in Power BI Desktop.** The export, the table layout and the
> relationships are tested in this repository, but the `.pbix` file has not been built yet,
> because Power BI Desktop runs only on Windows. The steps below are the plan for building it.

## 1. Export the model

```bash
uv run retail-review build          # once, to create data/warehouse.duckdb
uv run retail-review export-powerbi # writes exports/powerbi/*.parquet and manifest.json
```

| File | Grain | Notes |
|---|---|---|
| `fact_order_lines.parquet` | one de-duplicated order line | about 10 million rows for 2023-2026 |
| `dim_date`, `dim_item`, `dim_store`, `dim_category`, `dim_vendor` | one row per key | latest names and attributes (type 1) |
| `sku_performance`, `long_tail_candidates`, `dq_results`, ... | analysis tables | the same tables the report uses |

The fact table leaves out the line hash and the invoice id. They are unique text values on
every row, so they would take most of the model's memory and are not needed for analysis.

## 2. Build the model in Power BI Desktop

1. **Get data > Parquet**, and load every file in `exports/powerbi/`.
2. **Relationships** (Model view), all many-to-one, single direction, from the fact table:
   `order_date → dim_date[calendar_date]`, `item_number → dim_item`, `store_number → dim_store`,
   `category_code → dim_category`, `vendor_number → dim_vendor`. `manifest.json` lists them too.
3. **Mark `dim_date` as the date table** on `calendar_date`.
4. **Measures:** create a measures table and paste each measure from [`measures.dax`](measures.dax).
5. **Theme:** View > Themes > Browse for themes > [`theme.json`](theme.json). It uses the same
   colour-blind-checked palette as the HTML report.

## 3. Suggested pages

| Page | Visuals |
|---|---|
| Overview | KPI cards (Net Sales TTM, Gross Margin TTM, Net Sales YoY %), monthly Net Sales line |
| Assortment | Pareto of SKUs by margin (from `sku_performance`), delisting candidates table |
| Accounts | Net Sales by `dim_store[chain]`, map by `dim_store[county_name]` |
| Data quality | `dq_results` table with status, lines failing and dollars involved |

Save the file as `powerbi/retail_review.pbix` and add a screenshot to `docs/images/` once built.
