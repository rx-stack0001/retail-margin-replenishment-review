# Data-quality report

Built on December 2, 2026 from **11,473,795 raw order lines** published by the Iowa Department of Revenue, Alcohol & Tax Operations Division, Alcohol Operations Bureau (2023, 2024, 2025, 2026 extracts, data through November 30, 2026).

**Result:** 21 rules ran. 7 passed, 9 found issues that the pipeline treats, and 5 are informational. The three data-contract rules (DQ03, DQ04, DQ21) passed; if any fails, the build stops.

## Headline issues

1. **Duplicate lines:** 1,509,047 lines (13.2%) repeat another line exactly, worth $264.0M. 99.998% of them repeat a line already published in another export part, and 3 parts hold 100.00% of those. The other 29 repeat a line within the same file; some may be genuine repeat lines on one invoice, but nothing in the data tells them apart, so they are removed too. A naive sum overstates sales by 15.6%, and Dec 2025 by 100%.
2. **Price fields missing:** state cost and retail price are blank from Jan 2023 to Jun 2025 (64.7% of lines).
3. **Rounding incident:** in Nov 2025, Dec 2025 and Jan 2026, prices are rounded to whole dollars (624,817 lines, $104.9M). The months are found by a whole-dollar test, not hard-coded. Reported liters are truncated to whole liters in Nov 2025, Dec 2025 and Jan 2026, so volume is recomputed from bottles and bottle size.
4. **Invoice IDs change meaning:** from Sep 2025, one invoice_id covers every line of an invoice, so it can no longer key a line. Lines are keyed by a hash of every field instead.
5. **Pricing law holds:** with healthy price fields, the markup is exactly 50% on 99.96% of lines, and no item is priced differently for two stores on the same day.

## All rules

| Rule | Check | Lines checked | Lines failing | Share | Dollars involved | Severity | Status | Treatment |
|---|---|---:|---:|---:|---:|---|---|---|
| DQ01 | Exact duplicate lines | 11,473,795 | 1,509,047 | 13.15% | $264.0M | high | issue | Removed: one copy of each identical line is kept. duplicate_lines_by_file shows the export files they came from. |
| DQ02 | Invoice ID shared by several lines | 9,964,748 | 3,081,078 | 30.92% | $514.1M | info | info | From September 2025 the source reuses invoice_id across the lines of an invoice. Lines are keyed by a hash of every field instead. |
| DQ03 | Required field missing (date, store, item, bottles, sales) | 9,964,748 | 0 | 0.00% | $0 | high | pass | Data contract: the pipeline stops if any line fails. |
| DQ04 | Value present but unreadable as its type | 9,964,748 | 0 | 0.00% | $0 | high | pass | Data contract: the pipeline stops if any line fails. |
| DQ05 | Category missing | 9,964,748 | 26 | 0.00% | $66K | low | issue | Kept and grouped as Unclassified. |
| DQ06 | Category code missing from the category-group mapping | 9,964,748 | 0 | 0.00% | $0 | medium | pass | Shown as Unmapped. Add the code to seeds/category_groups.csv. |
| DQ07 | Store ZIP code or county missing | 9,964,748 | 5,809 | 0.06% | $1.3M | low | issue | Kept; location shown as Unknown. |
| DQ08 | Returns and credits (RINV invoices or zero/negative bottles) | 9,964,748 | 10,837 | 0.11% | -$1.6M | info | info | Kept in net sales. Left out of order counts, volatility and demand statistics. |
| DQ09 | State cost or retail price missing | 9,964,748 | 6,444,061 | 64.67% | $1.1B | medium | issue | Cost imputed at the markup observed in healthy months. Margin analysis uses the most recent twelve months, where prices exist. |
| DQ10 | Price fields rounded to whole dollars (source incident) | 9,964,748 | 624,817 | 6.27% | $104.9M | high | issue | Months flagged by the whole-dollar test: Nov 2025, Dec 2025, Jan 2026. Cost is imputed from the invoice total for those months. |
| DQ11 | Reported liters differ from bottles x bottle size (truncated) | 9,964,748 | 406,073 | 4.08% | $42.5M | medium | issue | Liters are recomputed from bottles and bottle size for every line. |
| DQ12 | Invoice total differs from bottles x list price (healthy months) | 2,893,491 | 48,894 | 1.69% | $234K | low | issue | Invoice total kept as revenue; the gap is treated as discounts and surcharges. |
| DQ13 | Retail price below state cost (healthy months) | 2,893,491 | 0 | 0.00% | $0 | high | pass | None expected: the state marks up its cost. |
| DQ14 | Markup differs from the standard markup (healthy months) | 2,893,491 | 1,030 | 0.04% | $175K | info | info | Kept. The law allows a higher markup on selected kinds of liquor if the average stays within 50%. |
| DQ15 | Same item and day priced differently across stores (healthy months) | 2,893,491 | 0 | 0.00% | $0 | medium | pass | None expected: the state must charge every licensee the same price. |
| DQ16 | Item changes category or vendor over time | 9,964,748 | 1,054,367 | 10.58% | $232.6M | low | issue | 936 items affected. SKU-level analysis uses each item's latest category and vendor. |
| DQ17 | Store number used with more than one store name | 9,964,748 | 766,957 | 7.70% | $107.9M | low | issue | 164 stores affected. The latest name is used. |
| DQ18 | Category code renamed during the period | 9,964,748 | 538,506 | 5.40% | $80.4M | info | info | 4 codes renamed. Latest name used; codes roll up through seeds/category_groups.csv. |
| DQ19 | Order date outside the year of its source file | 9,964,748 | 0 | 0.00% | $0 | medium | pass | Kept under its order date. |
| DQ20 | Unusually large order line (above the 99.99th percentile of bottles) | 9,964,748 | 994 | 0.01% | $22.1M | info | info | Kept and flagged for review. |
| DQ21 | Order date in the future | 9,964,748 | 0 | 0.00% | $0 | high | pass | Data contract: the pipeline stops if any line fails. |

## Duplicates by export file

| File | Duplicate lines | Duplicate sales | First order date | Last order date |
|---|---:|---:|---|---|
| `iowa_liquor_sales_2023_1260_rows_part_0005.csv` | 387,646 | $66.1M | 2023-11-11 | 2023-12-30 |
| `iowa_liquor_sales_2024_1261_rows_part_0005.csv` | 628,891 | $112.4M | 2024-10-08 | 2024-12-31 |
| `iowa_liquor_sales_2025_1262_rows_part_0003.csv` | 5 | $15K | 2025-09-02 | 2025-10-07 |
| `iowa_liquor_sales_2025_1262_rows_part_0004.csv` | 2 | $5,032 | 2025-12-08 | 2025-12-18 |
| `iowa_liquor_sales_2025_1262_rows_part_0005.csv` | 492,481 | $85.5M | 2025-10-24 | 2025-12-31 |
| `iowa_liquor_sales_2026_1263_rows_part_0001.csv` | 1 | $5,481 | 2026-03-26 | 2026-03-26 |
| `iowa_liquor_sales_2026_1263_rows_part_0002.csv` | 12 | $1,648 | 2026-06-12 | 2026-06-26 |
| `iowa_liquor_sales_2026_1263_rows_part_0003.csv` | 1 | $34 | 2026-08-12 | 2026-08-12 |
| `iowa_liquor_sales_2026_1263_rows_part_0004.csv` | 8 | $360 | 2026-11-19 | 2026-11-27 |

## Field health by month (months with price fields)

| Month | Lines | Whole-dollar retail | Total = bottles × list | Whole-liter volume | Price fields | Volume fields |
|---|---:|---:|---:|---:|---|---|
| Jul 2025 | 210,029 | 15.4% | 93.2% | 35.4% | healthy | healthy |
| Aug 2025 | 204,260 | 16.2% | 99.0% | 34.9% | healthy | healthy |
| Sep 2025 | 206,158 | 16.4% | 99.6% | 34.6% | healthy | healthy |
| Oct 2025 | 214,815 | 16.8% | 97.7% | 35.5% | healthy | healthy |
| Nov 2025 | 195,311 | 100.0% | 35.3% | 100.0% | **rounded** | **truncated** |
| Dec 2025 | 246,511 | 100.0% | 34.1% | 100.0% | **rounded** | **truncated** |
| Jan 2026 | 182,995 | 100.0% | 34.3% | 100.0% | **rounded** | **truncated** |
| Feb 2026 | 174,168 | 16.2% | 99.5% | 34.8% | healthy | healthy |
| Mar 2026 | 201,946 | 16.7% | 98.5% | 34.0% | healthy | healthy |
| Apr 2026 | 199,762 | 16.5% | 99.1% | 33.7% | healthy | healthy |
| May 2026 | 206,075 | 16.8% | 99.5% | 33.5% | healthy | healthy |
| Jun 2026 | 219,911 | 17.3% | 97.4% | 33.6% | healthy | healthy |
| Jul 2026 | 217,782 | 17.0% | 99.1% | 33.8% | healthy | healthy |
| Aug 2026 | 201,555 | 17.4% | 99.0% | 33.1% | healthy | healthy |
| Sep 2026 | 210,648 | 17.9% | 97.9% | 32.5% | healthy | healthy |
| Oct 2026 | 214,908 | 16.9% | 99.4% | 34.0% | healthy | healthy |
| Nov 2026 | 213,853 | 17.4% | 97.8% | 33.2% | healthy | healthy |

## Control totals

| Year | Raw lines | Duplicates | Clean lines | Fact lines | Net sales | Fact ties to clean |
|---|---:|---:|---:|---:|---:|---|
| 2023 | 3,027,203 | 387,646 | 2,639,557 | 2,639,557 | $446.1M | yes |
| 2024 | 3,219,866 | 628,891 | 2,590,975 | 2,590,975 | $447.2M | yes |
| 2025 | 2,983,101 | 492,488 | 2,490,613 | 2,490,613 | $424.8M | yes |
| 2026 | 2,243,625 | 22 | 2,243,603 | 2,243,603 | $376.4M | yes |

---
*Generated by `retail-review build` from the rules in `sql/06_data_quality.sql`. Data: State of Iowa, CC BY 4.0.*
