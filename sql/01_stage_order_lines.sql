/*
Purpose : Type, trim and flag every raw order line. Duplicates are kept at this stage.
Inputs  : raw_order_lines (canonical column names, every value VARCHAR)
Outputs : stg_order_lines (temporary; one row per raw row)
Check   : row count equals raw_order_lines (asserted by the pipeline)
*/
CREATE OR REPLACE TEMP TABLE stg_order_lines AS
SELECT
    raw_row_id,
    source_file,
    -- Fingerprint of every business column, used to find exact duplicate lines.
    md5(
        concat_ws(
            '|',
            coalesce(invoice_id, '<null>'),
            coalesce(order_date, '<null>'),
            coalesce(store_number, '<null>'),
            coalesce(store_name, '<null>'),
            coalesce(store_address, '<null>'),
            coalesce(store_city, '<null>'),
            coalesce(store_zip, '<null>'),
            coalesce(county_fips, '<null>'),
            coalesce(county_name, '<null>'),
            coalesce(category_code, '<null>'),
            coalesce(category_name, '<null>'),
            coalesce(vendor_number, '<null>'),
            coalesce(vendor_name, '<null>'),
            coalesce(item_number, '<null>'),
            coalesce(item_description, '<null>'),
            coalesce(pack, '<null>'),
            coalesce(bottle_volume_ml, '<null>'),
            coalesce(state_bottle_cost, '<null>'),
            coalesce(state_bottle_retail, '<null>'),
            coalesce(bottles, '<null>'),
            coalesce(sales_dollars, '<null>'),
            coalesce(volume_liters, '<null>'),
            coalesce(volume_gallons, '<null>')
        )
    ) AS line_hash,
    nullif(trim(invoice_id), '') AS invoice_id,
    try_cast(order_date AS DATE) AS order_date,
    nullif(trim(store_number), '') AS store_number,
    nullif(upper(trim(store_name)), '') AS store_name,
    nullif(upper(trim(store_address)), '') AS store_address,
    nullif(upper(trim(store_city)), '') AS store_city,
    nullif(regexp_replace(trim(store_zip), '\.0$', ''), '') AS store_zip,
    nullif(trim(county_fips), '') AS county_fips,
    nullif(upper(trim(county_name)), '') AS county_name,
    nullif(trim(category_code), '') AS category_code,
    nullif(upper(trim(category_name)), '') AS category_name,
    nullif(trim(vendor_number), '') AS vendor_number,
    nullif(upper(trim(vendor_name)), '') AS vendor_name,
    nullif(trim(item_number), '') AS item_number,
    nullif(upper(trim(item_description)), '') AS item_description,
    try_cast(pack AS INTEGER) AS pack,
    try_cast(bottle_volume_ml AS INTEGER) AS bottle_volume_ml,
    try_cast(state_bottle_cost AS DECIMAL(12, 2)) AS state_bottle_cost,
    try_cast(state_bottle_retail AS DECIMAL(12, 2)) AS state_bottle_retail,
    try_cast(bottles AS INTEGER) AS bottles,
    try_cast(sales_dollars AS DECIMAL(14, 2)) AS sales_dollars,
    try_cast(volume_liters AS DECIMAL(14, 2)) AS volume_liters_reported,
    coalesce(starts_with(upper(trim(invoice_id)), 'RINV'), FALSE) AS is_return_invoice,
    -- A value is present in the file but cannot be read as its type.
    (
        (try_cast(order_date AS DATE) IS NULL AND nullif(trim(order_date), '') IS NOT NULL)
        OR (try_cast(pack AS INTEGER) IS NULL AND nullif(trim(pack), '') IS NOT NULL)
        OR (
            try_cast(bottle_volume_ml AS INTEGER) IS NULL
            AND nullif(trim(bottle_volume_ml), '') IS NOT NULL
        )
        OR (
            try_cast(state_bottle_cost AS DECIMAL(12, 2)) IS NULL
            AND nullif(trim(state_bottle_cost), '') IS NOT NULL
        )
        OR (
            try_cast(state_bottle_retail AS DECIMAL(12, 2)) IS NULL
            AND nullif(trim(state_bottle_retail), '') IS NOT NULL
        )
        OR (try_cast(bottles AS INTEGER) IS NULL AND nullif(trim(bottles), '') IS NOT NULL)
        OR (
            try_cast(sales_dollars AS DECIMAL(14, 2)) IS NULL
            AND nullif(trim(sales_dollars), '') IS NOT NULL
        )
    ) AS has_parse_error
FROM raw_order_lines;
