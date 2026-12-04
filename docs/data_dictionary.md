# Data dictionary

Tables saved in `data/warehouse.duckdb` and exported to `reports/tables/*.csv`. Money is in US
dollars; "window" means the trailing twelve complete months unless stated otherwise.

## Source columns

The raw files use the Iowa Data Hub names (left). `schema.py` maps them, and the older portal
names, to the canonical names (right).

| Data Hub column | Canonical | Meaning |
|---|---|---|
| `invoice_id` | `invoice_id` | Invoice id. Before September 2025 one per line; after, one per invoice. `RINV` = return. |
| `ordered_on` | `order_date` | Order date |
| `store_no`, `store_name`, `store_address`, `store_city`, `store_zip_code` | `store_*` | The licensed store that ordered |
| `county_fips_code`, `county_name` | `county_fips`, `county_name` | The store's county |
| `category_code`, `category_name` | same | Iowa's product category |
| `vendor_number`, `vendor_name` | same | The supplier |
| `item_no`, `im_desc` | `item_number`, `item_description` | The product (SKU) |
| `pack`, `bottle_volume_ml` | same | Bottles per case, bottle size |
| `state_bottle_cost`, `state_bottle_retail` | same | The state's cost and its price to stores (blank or rounded in some months) |
| `sales_bottles`, `sales_dollars` | `bottles`, `sales_dollars` | Bottles and invoice total |
| `sales_liters`, `sales_gallons` | `volume_liters`, `volume_gallons` | Reported volume (truncated in some months) |

## Star schema

### `fact_order_lines` (one row per distinct order line)

| Column | Type | Description |
|---|---|---|
| `order_line_key` | text | MD5 of all 23 raw fields |
| `invoice_id` | text | As published |
| `order_date`, `order_month`, `order_week` | date | Order date; first day of its month; Monday of its week |
| `store_number`, `item_number`, `category_code`, `vendor_number` | text | Keys to the dimensions (`UNCLASSIFIED` when the category is blank) |
| `pack`, `bottle_volume_ml`, `bottles` | integer | Case size, bottle size, bottles |
| `net_sales` | decimal | Invoice total; negative on returns |
| `volume_liters` | double | Bottles × bottle size ÷ 1000 |
| `is_return` | boolean | `RINV` invoice or bottles ≤ 0 |
| `is_split_case` | boolean | Bottles not a whole number of cases |
| `cost_basis` | text | `reported` (price fields usable) or `imputed` |
| `cost_of_goods`, `gross_margin` | double | See [methodology](methodology.md#2-measures) |

### Dimensions

| Table | Key | Main columns |
|---|---|---|
| `dim_date` | `calendar_date` | `calendar_year`, `month_start`, `week_start`, `iso_day_of_week`, `is_weekend` |
| `dim_item` | `item_number` | latest `item_description`, `category_code`, `vendor_number`, `pack`, `bottle_volume_ml`; `category_variants`, `vendor_variants`; first and last order dates |
| `dim_store` | `store_number` | latest name, address, city, ZIP, county; `chain`; `name_variants`; first and last order dates |
| `dim_category` | `category_code` | latest `category_name`, `category_group` (from the seed; `Unmapped` if absent), `name_variants` |
| `dim_vendor` | `vendor_number` | latest `vendor_name`, `name_variants` |

## Audit tables

| Table | Grain | Columns |
|---|---|---|
| `dq_results` | one rule | `rule_id`, `dimension`, `rule_name`, `rows_checked`, `rows_failed`, `share_failed`, `dollars_affected`, `severity`, `status` (pass / issue / info), `treatment` |
| `duplicate_lines_by_file` | one export file | `duplicate_rows`, `repeated_from_other_files`, `duplicate_sales`, first and last order dates |
| `field_health_by_month` | one month | `line_count`, `priced_lines`, `share_whole_dollar_retail`, `share_total_matches_list`, `share_whole_liters`, `distinct_invoice_ids`, `is_price_reliable`, `is_volume_truncated`, `invoice_id_repeats` |
| `pricing_reference` | one row | `observed_markup`, `healthy_priced_lines`, `share_at_fifty_percent` |
| `control_totals` | one year | raw, duplicate, clean and fact lines and sales; `fact_ties_to_clean` |
| `monthly_raw_vs_clean` | one month | raw and clean lines and sales; `overstatement` = raw ÷ clean − 1 |

## Analysis tables

| Table | Grain | Columns |
|---|---|---|
| `sku_performance` | one SKU in the window | description, size, pack, group, category, vendor; `net_sales`, `cost_of_goods`, `gross_margin`, `imputed_margin`, `margin_rate`; `bottles`, `volume_liters`, `order_lines`, `split_case_lines`, `stores_ordering`, `weeks_with_orders`; `margin_rank`, `cumulative_sku_share`, `cumulative_margin_share`, `abc_class`, `is_one_off_purchase` |
| `long_tail_candidates` | one candidate SKU | same columns as `sku_performance` |
| `long_tail_summary` | one row | candidate counts and shares, margin and sales at risk |
| `category_volatility` | one category group | `store_segments`, `median_cv`, `share_segments_cv_above_1`, `median_weeks_with_orders`, `split_case_share` |
| `sku_demand_stats` | one class-A SKU | `mean_weekly_bottles`, `sd_weekly_bottles`, `unit_cost`, `weeks_in_window` |
| `monthly_category_sales` | month × category group (and `All categories`) | `net_sales`, `bottles`, `volume_liters`, `order_lines` |
| `price_volume_mix` | one bridge step | `step_order`, `step`, `amount` |
| `key_accounts` | one chain | `stores`, `net_sales`, `prior_net_sales`, `share_of_sales`, `growth` |

## Python outputs

| Table | Columns |
|---|---|
| `forecast_backtest` | `month_start`, `category_group`, `fold`, `actual`, `ets`, `ets_spec`, `seasonal_naive` |
| `forecast_accuracy` | `category_group`, `model`, `wape`, `mape`, `bias`, `is_champion` |
| `forecast_next_months` | `month_start`, `category_group`, `forecast`, `lower`, `upper`, `model`, `spec` |
| `reorder_policy` | `sku_demand_stats` columns plus `service_level`, `lead_time_weeks`, `z`, `safety_stock_bottles`, `reorder_point_bottles`, `safety_stock_value`, `cv_weekly` |
