/*
Purpose : Conformed dimensions for stores, items, vendors, categories and dates.
Inputs  : order_lines, seed_category_groups, seed_chains; variables min_date, max_date
Outputs : dim_category, dim_vendor, dim_item, dim_store, dim_date
Rule    : attributes that drift over time (names, categories) take their latest recorded value
          (a type-1 dimension). How often they drift is counted for the data-quality report.
*/
CREATE OR REPLACE TABLE dim_category AS
WITH latest AS (
    SELECT
        category_code,
        arg_max(category_name, order_date) AS category_name,
        count(DISTINCT category_name) AS name_variants,
        min(order_date) AS first_order_date,
        max(order_date) AS last_order_date
    FROM order_lines
    WHERE category_code IS NOT NULL
    GROUP BY category_code
)

SELECT
    l.category_code,
    l.category_name,
    coalesce(s.category_group, 'Unmapped') AS category_group,
    l.name_variants,
    l.first_order_date,
    l.last_order_date
FROM latest AS l
LEFT JOIN seed_category_groups AS s ON l.category_code = s.category_code
UNION ALL
SELECT
    'UNCLASSIFIED' AS category_code,
    'UNCLASSIFIED' AS category_name,
    'Unclassified' AS category_group,
    0 AS name_variants,
    NULL AS first_order_date,
    NULL AS last_order_date;

CREATE OR REPLACE TABLE dim_vendor AS
SELECT
    vendor_number,
    arg_max(vendor_name, order_date) AS vendor_name,
    count(DISTINCT vendor_name) AS name_variants
FROM order_lines
WHERE vendor_number IS NOT NULL
GROUP BY vendor_number;

CREATE OR REPLACE TABLE dim_item AS
SELECT
    item_number,
    arg_max(item_description, order_date) AS item_description,
    coalesce(arg_max(category_code, order_date), 'UNCLASSIFIED') AS category_code,
    arg_max(vendor_number, order_date) AS vendor_number,
    arg_max(pack, order_date) AS pack,
    arg_max(bottle_volume_ml, order_date) AS bottle_volume_ml,
    count(DISTINCT category_code) AS category_variants,
    count(DISTINCT vendor_number) AS vendor_variants,
    min(order_date) AS first_order_date,
    max(order_date) AS last_order_date
FROM order_lines
GROUP BY item_number;

CREATE OR REPLACE TABLE dim_store AS
WITH latest AS (
    SELECT
        store_number,
        arg_max(store_name, order_date) AS store_name,
        arg_max(store_address, order_date) AS store_address,
        arg_max(store_city, order_date) AS store_city,
        arg_max(store_zip, order_date) AS store_zip,
        arg_max(county_fips, order_date) AS county_fips,
        arg_max(county_name, order_date) AS county_name,
        count(DISTINCT store_name) AS name_variants,
        min(order_date) AS first_order_date,
        max(order_date) AS last_order_date
    FROM order_lines
    GROUP BY store_number
),

store_chain AS (
    SELECT
        l.store_number,
        arg_min(c.chain, CAST(c.priority AS INTEGER)) AS chain  -- noqa: RF04
    FROM latest AS l
    INNER JOIN seed_chains AS c ON regexp_matches(l.store_name, c.pattern)
    GROUP BY l.store_number
)

SELECT
    l.*,
    coalesce(sc.chain, 'Independent & other') AS chain  -- noqa: RF04
FROM latest AS l
LEFT JOIN store_chain AS sc ON l.store_number = sc.store_number;

CREATE OR REPLACE TABLE dim_date AS
SELECT
    CAST(d.range AS DATE) AS calendar_date,
    year(d.range) AS calendar_year,
    CAST(date_trunc('month', d.range) AS DATE) AS month_start,
    CAST(date_trunc('week', d.range) AS DATE) AS week_start,
    isodow(d.range) AS iso_day_of_week,
    isodow(d.range) >= 6 AS is_weekend
FROM range(
    CAST(getvariable('min_date') AS TIMESTAMP),
    CAST(getvariable('max_date') AS TIMESTAMP) + INTERVAL 1 DAY,
    INTERVAL 1 DAY
) AS d;
