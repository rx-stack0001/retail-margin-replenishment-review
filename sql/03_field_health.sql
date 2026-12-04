/*
Purpose : Score the price and volume fields month by month, so source-system incidents are
          detected from the data instead of being hard-coded.
Inputs  : order_lines; variables price_rounding_threshold
Outputs : field_health_by_month, pricing_reference
Notes   : Iowa law sets one wholesale price for every licensee, at a markup of up to 50% on the
          state's cost (Iowa Code 123.24). In a healthy month most lines therefore carry cents and
          the invoice total equals bottles x list price.
*/
CREATE OR REPLACE TABLE field_health_by_month AS
WITH monthly AS (
    SELECT
        CAST(date_trunc('month', order_date) AS DATE) AS order_month,
        count(*) AS line_count,
        count(*) FILTER (
            WHERE state_bottle_cost IS NOT NULL AND state_bottle_retail IS NOT NULL
        ) AS priced_lines,
        avg(
            CASE WHEN state_bottle_retail = floor(state_bottle_retail) THEN 1.0 ELSE 0.0 END
        ) FILTER (WHERE state_bottle_retail IS NOT NULL) AS share_whole_dollar_retail,
        avg(
            CASE
                WHEN abs(sales_dollars - bottles * state_bottle_retail) <= 0.01 THEN 1.0
                ELSE 0.0
            END
        ) FILTER (
            WHERE state_bottle_retail IS NOT NULL AND bottles > 0
        ) AS share_total_matches_list,
        avg(
            CASE WHEN volume_liters_reported = floor(volume_liters_reported) THEN 1.0 ELSE 0.0 END
        ) FILTER (WHERE volume_liters_reported IS NOT NULL) AS share_whole_liters,
        count(DISTINCT invoice_id) AS distinct_invoice_ids
    FROM order_lines
    GROUP BY order_month
)

SELECT
    *,
    priced_lines > 0
    AND share_whole_dollar_retail < getvariable('price_rounding_threshold') AS is_price_reliable,
    coalesce(share_whole_liters >= getvariable('price_rounding_threshold'), FALSE)
        AS is_volume_truncated,
    distinct_invoice_ids < line_count AS invoice_id_repeats
FROM monthly
ORDER BY order_month;

-- The markup actually applied in months whose price fields are healthy. It is used to impute
-- cost where the fields are blank or rounded. Falls back to the statutory 50% when no month
-- is healthy (for example, a sample with no price fields at all).
CREATE OR REPLACE TABLE pricing_reference AS
WITH healthy_lines AS (
    SELECT
        o.state_bottle_cost,
        o.state_bottle_retail
    FROM order_lines AS o
    INNER JOIN field_health_by_month AS h
        ON CAST(date_trunc('month', o.order_date) AS DATE) = h.order_month
    WHERE
        h.is_price_reliable
        AND o.bottles > 0
        AND o.state_bottle_cost > 0
)

SELECT
    coalesce(
        median((state_bottle_retail - state_bottle_cost) / state_bottle_cost), 0.5
    ) AS observed_markup,
    count(*) AS healthy_priced_lines,
    avg(
        CASE
            WHEN
                abs((state_bottle_retail - state_bottle_cost) / state_bottle_cost - 0.5) < 0.005
                THEN 1.0
            ELSE 0.0
        END
    ) AS share_at_fifty_percent
FROM healthy_lines;
