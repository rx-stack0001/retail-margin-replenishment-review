/*
Purpose : Data-quality audit. One row per rule: lines checked, lines failing, dollars involved,
          severity, and the treatment the pipeline applies.
Inputs  : stg_order_lines, order_lines, field_health_by_month, pricing_reference, dim_item,
          dim_store, dim_category, seed_category_groups
Outputs : dq_results
Contract: DQ03, DQ04 and DQ21 must pass or the pipeline stops.
*/
-- UNION ALL branches take their column names from the first branch.
-- noqa: disable=AL03
CREATE OR REPLACE TABLE dq_results AS
WITH lines AS (
    SELECT
        *,
        CAST(date_trunc('month', order_date) AS DATE) AS order_month
    FROM order_lines
),

totals AS (
    SELECT
        count(*) AS line_count,
        sum(sales_dollars) AS sales
    FROM lines
),

raw_totals AS (
    SELECT
        count(*) AS line_count,
        sum(sales_dollars) AS sales
    FROM stg_order_lines
),

healthy AS (
    SELECT l.*
    FROM lines AS l
    INNER JOIN field_health_by_month AS h ON l.order_month = h.order_month
    WHERE h.is_price_reliable AND l.state_bottle_retail IS NOT NULL AND l.bottles > 0
),

flagged_price_months AS (
    SELECT order_month
    FROM field_health_by_month
    WHERE priced_lines > 0 AND NOT is_price_reliable
),

flagged_volume_months AS (
    SELECT order_month
    FROM field_health_by_month
    WHERE is_volume_truncated
),

repeated_invoice_ids AS (
    SELECT invoice_id
    FROM lines
    GROUP BY invoice_id
    HAVING count(*) > 1
),

price_conflicts AS (
    SELECT
        item_number,
        order_date
    FROM healthy
    GROUP BY item_number, order_date
    HAVING count(DISTINCT state_bottle_retail) > 1
),

drifting_items AS (
    SELECT item_number
    FROM dim_item
    WHERE category_variants > 1 OR vendor_variants > 1
),

renamed_stores AS (
    SELECT store_number
    FROM dim_store
    WHERE name_variants > 1
),

renamed_categories AS (
    SELECT category_code
    FROM dim_category
    WHERE name_variants > 1
),

quantity_limit AS (
    SELECT quantile_cont(bottles, 0.9999) AS p9999
    FROM lines
    WHERE bottles > 0
),

rules AS (
    SELECT
        'DQ01' AS rule_id,
        'Uniqueness' AS dimension,
        'Exact duplicate lines' AS rule_name,
        r.line_count AS rows_checked,
        r.line_count - t.line_count AS rows_failed,
        CAST(r.sales - t.sales AS DECIMAL(18, 2)) AS dollars_affected,
        'high' AS severity,
        'Removed: one copy of each identical line is kept. duplicate_lines_by_file shows the '
        || 'export files they came from.' AS treatment
    FROM raw_totals AS r, totals AS t

    UNION ALL
    SELECT
        'DQ02',
        'Uniqueness',
        'Invoice ID shared by several lines',
        count(*),
        count(*) FILTER (
            WHERE l.invoice_id IN (SELECT r.invoice_id FROM repeated_invoice_ids AS r)
        ),
        CAST(
            sum(l.sales_dollars) FILTER (
                WHERE l.invoice_id IN (SELECT r.invoice_id FROM repeated_invoice_ids AS r)
            ) AS DECIMAL(18, 2)
        ),
        'info',
        'From '
        || coalesce(
            (
                SELECT strftime(min(h.order_month), '%B %Y')
                FROM field_health_by_month AS h
                WHERE h.invoice_id_repeats
            ),
            'no month'
        )
        || ' the source reuses invoice_id across the lines of an invoice. Lines are keyed by a '
        || 'hash of every field instead.'
    FROM lines AS l

    UNION ALL
    SELECT
        'DQ03',
        'Completeness',
        'Required field missing (date, store, item, bottles, sales)',
        count(*),
        count(*) FILTER (
            WHERE
            order_date IS NULL
            OR store_number IS NULL
            OR item_number IS NULL
            OR bottles IS NULL
            OR sales_dollars IS NULL
        ),
        CAST(
            sum(sales_dollars) FILTER (
                WHERE order_date IS NULL OR store_number IS NULL OR item_number IS NULL
            ) AS DECIMAL(18, 2)
        ),
        'high',
        'Data contract: the pipeline stops if any line fails.'
    FROM lines

    UNION ALL
    SELECT
        'DQ04',
        'Validity',
        'Value present but unreadable as its type',
        count(*),
        count(*) FILTER (WHERE has_parse_error),
        CAST(sum(sales_dollars) FILTER (WHERE has_parse_error) AS DECIMAL(18, 2)),
        'high',
        'Data contract: the pipeline stops if any line fails.'
    FROM lines

    UNION ALL
    SELECT
        'DQ05',
        'Completeness',
        'Category missing',
        count(*),
        count(*) FILTER (WHERE category_code IS NULL),
        CAST(sum(sales_dollars) FILTER (WHERE category_code IS NULL) AS DECIMAL(18, 2)),
        'low',
        'Kept and grouped as Unclassified.'
    FROM lines

    UNION ALL
    SELECT
        'DQ06',
        'Conformity',
        'Category code missing from the category-group mapping',
        count(*),
        count(*) FILTER (
            WHERE
            category_code IS NOT NULL
            AND category_code NOT IN (SELECT s.category_code FROM seed_category_groups AS s)
        ),
        CAST(
            sum(sales_dollars) FILTER (
                WHERE
                category_code IS NOT NULL
                AND category_code NOT IN (SELECT s.category_code FROM seed_category_groups AS s)
            ) AS DECIMAL(18, 2)
        ),
        'medium',
        'Shown as Unmapped. Add the code to seeds/category_groups.csv.'
    FROM lines

    UNION ALL
    SELECT
        'DQ07',
        'Completeness',
        'Store ZIP code or county missing',
        count(*),
        count(*) FILTER (WHERE store_zip IS NULL OR county_name IS NULL),
        CAST(
            sum(sales_dollars) FILTER (WHERE store_zip IS NULL OR county_name IS NULL)
            AS DECIMAL(18, 2)
        ),
        'low',
        'Kept; location shown as Unknown.'
    FROM lines

    UNION ALL
    SELECT
        'DQ08',
        'Validity',
        'Returns and credits (RINV invoices or zero/negative bottles)',
        count(*),
        count(*) FILTER (WHERE is_return_invoice OR bottles <= 0),
        CAST(sum(sales_dollars) FILTER (WHERE is_return_invoice OR bottles <= 0) AS DECIMAL(18, 2)),
        'info',
        'Kept in net sales. Left out of order counts, volatility and demand statistics.'
    FROM lines

    UNION ALL
    SELECT
        'DQ09',
        'Completeness',
        'State cost or retail price missing',
        count(*),
        count(*) FILTER (WHERE state_bottle_cost IS NULL OR state_bottle_retail IS NULL),
        CAST(
            sum(sales_dollars) FILTER (
                WHERE state_bottle_cost IS NULL OR state_bottle_retail IS NULL
            ) AS DECIMAL(18, 2)
        ),
        'medium',
        'Cost imputed at the markup observed in healthy months. Margin analysis uses the most '
        || 'recent twelve months, where prices exist.'
    FROM lines

    UNION ALL
    SELECT
        'DQ10',
        'Accuracy',
        'Price fields rounded to whole dollars (source incident)',
        count(*),
        count(*) FILTER (
            WHERE
            order_month IN (SELECT m.order_month FROM flagged_price_months AS m)
            AND state_bottle_retail IS NOT NULL
        ),
        CAST(
            sum(sales_dollars) FILTER (
                WHERE
                order_month IN (SELECT m.order_month FROM flagged_price_months AS m)
                AND state_bottle_retail IS NOT NULL
            ) AS DECIMAL(18, 2)
        ),
        'high',
        'Months flagged by the whole-dollar test: '
        || coalesce(
            (
                SELECT string_agg(strftime(m.order_month, '%b %Y'), ', ' ORDER BY m.order_month)
                FROM flagged_price_months AS m
            ),
            'none'
        )
        || '. Cost is imputed from the invoice total for those months.'
    FROM lines

    UNION ALL
    SELECT
        'DQ11',
        'Accuracy',
        'Reported liters differ from bottles x bottle size (truncated)',
        count(*),
        count(*) FILTER (
            WHERE
            order_month IN (SELECT m.order_month FROM flagged_volume_months AS m)
            AND abs(volume_liters_reported - bottles * bottle_volume_ml / 1000.0) > 0.01
        ),
        CAST(
            sum(sales_dollars) FILTER (
                WHERE
                order_month IN (SELECT m.order_month FROM flagged_volume_months AS m)
                AND abs(volume_liters_reported - bottles * bottle_volume_ml / 1000.0) > 0.01
            ) AS DECIMAL(18, 2)
        ),
        'medium',
        'Liters are recomputed from bottles and bottle size for every line.'
    FROM lines

    UNION ALL
    SELECT
        'DQ12',
        'Consistency',
        'Invoice total differs from bottles x list price (healthy months)',
        count(*),
        count(*) FILTER (WHERE abs(sales_dollars - bottles * state_bottle_retail) > 0.01),
        CAST(
            sum(sales_dollars - bottles * state_bottle_retail) FILTER (
                WHERE abs(sales_dollars - bottles * state_bottle_retail) > 0.01
            ) AS DECIMAL(18, 2)
        ),
        'low',
        'Invoice total kept as revenue; the gap is treated as discounts and surcharges.'
    FROM healthy

    UNION ALL
    SELECT
        'DQ13',
        'Validity',
        'Retail price below state cost (healthy months)',
        count(*),
        count(*) FILTER (WHERE state_bottle_retail < state_bottle_cost),
        CAST(
            sum(sales_dollars) FILTER (WHERE state_bottle_retail < state_bottle_cost)
            AS DECIMAL(18, 2)
        ),
        'high',
        'None expected: the state marks up its cost.'
    FROM healthy

    UNION ALL
    SELECT
        'DQ14',
        'Consistency',
        'Markup differs from the standard markup (healthy months)',
        count(*),
        count(*) FILTER (
            WHERE
            h.state_bottle_cost > 0
            AND abs(
                (h.state_bottle_retail - h.state_bottle_cost) / h.state_bottle_cost
                - p.observed_markup
            )
            > 0.005
        ),
        CAST(
            sum(h.sales_dollars) FILTER (
                WHERE
                h.state_bottle_cost > 0
                AND abs(
                    (h.state_bottle_retail - h.state_bottle_cost) / h.state_bottle_cost
                    - p.observed_markup
                )
                > 0.005
            ) AS DECIMAL(18, 2)
        ),
        'info',
        'Kept. The law allows a higher markup on selected kinds of liquor if the average stays '
        || 'within 50%.'
    FROM healthy AS h
    CROSS JOIN pricing_reference AS p

    UNION ALL
    SELECT
        'DQ15',
        'Consistency',
        'Same item and day priced differently across stores (healthy months)',
        count(*),
        count(pc.item_number),
        CAST(sum(h.sales_dollars) FILTER (WHERE pc.item_number IS NOT NULL) AS DECIMAL(18, 2)),
        'medium',
        'None expected: the state must charge every licensee the same price.'
    FROM healthy AS h
    LEFT JOIN price_conflicts AS pc
        ON h.item_number = pc.item_number AND h.order_date = pc.order_date

    UNION ALL
    SELECT
        'DQ16',
        'Consistency',
        'Item changes category or vendor over time',
        count(*),
        count(d.item_number),
        CAST(sum(l.sales_dollars) FILTER (WHERE d.item_number IS NOT NULL) AS DECIMAL(18, 2)),
        'low',
        CAST((SELECT count(*) FROM drifting_items) AS VARCHAR)
        || ' items affected. SKU-level analysis uses each item''s latest category and vendor.'
    FROM lines AS l
    LEFT JOIN drifting_items AS d ON l.item_number = d.item_number

    UNION ALL
    SELECT
        'DQ17',
        'Consistency',
        'Store number used with more than one store name',
        count(*),
        count(rs.store_number),
        CAST(sum(l.sales_dollars) FILTER (WHERE rs.store_number IS NOT NULL) AS DECIMAL(18, 2)),
        'low',
        CAST((SELECT count(*) FROM renamed_stores) AS VARCHAR)
        || ' stores affected. The latest name is used.'
    FROM lines AS l
    LEFT JOIN renamed_stores AS rs ON l.store_number = rs.store_number

    UNION ALL
    SELECT
        'DQ18',
        'Consistency',
        'Category code renamed during the period',
        count(*),
        count(rc.category_code),
        CAST(sum(l.sales_dollars) FILTER (WHERE rc.category_code IS NOT NULL) AS DECIMAL(18, 2)),
        'info',
        CAST((SELECT count(*) FROM renamed_categories) AS VARCHAR)
        || ' codes renamed. Latest name used; codes roll up through seeds/category_groups.csv.'
    FROM lines AS l
    LEFT JOIN renamed_categories AS rc ON l.category_code = rc.category_code

    UNION ALL
    SELECT
        'DQ19',
        'Timeliness',
        'Order date outside the year of its source file',
        count(*),
        count(*) FILTER (
            WHERE
            regexp_extract(source_file, '(20[0-9]{2})', 1) <> ''
            AND year(order_date)
            <> CAST(regexp_extract(source_file, '(20[0-9]{2})', 1) AS INTEGER)
        ),
        CAST(
            sum(sales_dollars) FILTER (
                WHERE
                regexp_extract(source_file, '(20[0-9]{2})', 1) <> ''
                AND year(order_date)
                <> CAST(regexp_extract(source_file, '(20[0-9]{2})', 1) AS INTEGER)
            ) AS DECIMAL(18, 2)
        ),
        'medium',
        'Kept under its order date.'
    FROM lines

    UNION ALL
    SELECT
        'DQ20',
        'Validity',
        'Unusually large order line (above the 99.99th percentile of bottles)',
        count(*),
        count(*) FILTER (WHERE l.bottles > q.p9999),
        CAST(sum(l.sales_dollars) FILTER (WHERE l.bottles > q.p9999) AS DECIMAL(18, 2)),
        'info',
        'Kept and flagged for review.'
    FROM lines AS l
    CROSS JOIN quantity_limit AS q

    UNION ALL
    SELECT
        'DQ21',
        'Timeliness',
        'Order date in the future',
        count(*),
        count(*) FILTER (WHERE order_date > current_date),
        CAST(sum(sales_dollars) FILTER (WHERE order_date > current_date) AS DECIMAL(18, 2)),
        'high',
        'Data contract: the pipeline stops if any line fails.'
    FROM lines
)

SELECT
    rule_id,
    dimension,
    rule_name,
    rows_checked,
    rows_failed,
    rows_failed / nullif(rows_checked, 0) AS share_failed,
    coalesce(dollars_affected, 0) AS dollars_affected,
    severity,
    CASE
        WHEN rows_failed = 0 THEN 'pass'
        WHEN severity = 'info' THEN 'info'
        ELSE 'issue'
    END AS status,
    treatment
FROM rules
ORDER BY rule_id;
