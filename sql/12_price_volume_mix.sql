/*
Purpose : Price-volume-mix bridge from the prior trailing window to the current one, by SKU.
Inputs  : fact_order_lines; variables ttm_start, ttm_end, prior_ttm_start, prior_ttm_end
Outputs : pvm_sku, price_volume_mix
Method  : Q = net bottles, P = net sales / net bottles. For SKUs sold in both windows:
            volume = (Q1 - Q0) x P0          (P0 = average price of those SKUs in the prior window)
            mix    = sum(Q1_i x P0_i) - Q1 x P0
            price  = sum(Q1_i x (P1_i - P0_i))
          SKUs sold in only one window enter as "New SKUs" or "Discontinued SKUs".
          Prior sales + all effects = current sales (asserted by the pipeline).
*/
CREATE OR REPLACE TABLE pvm_sku AS
WITH current_window AS (
    SELECT
        item_number,
        sum(net_sales) AS sales,
        sum(bottles) AS bottles
    FROM fact_order_lines
    WHERE order_date BETWEEN getvariable('ttm_start') AND getvariable('ttm_end')
    GROUP BY item_number
),

prior_window AS (
    SELECT
        item_number,
        sum(net_sales) AS sales,
        sum(bottles) AS bottles
    FROM fact_order_lines
    WHERE order_date BETWEEN getvariable('prior_ttm_start') AND getvariable('prior_ttm_end')
    GROUP BY item_number
)

SELECT
    coalesce(c.item_number, p.item_number) AS item_number,
    CAST(coalesce(p.sales, 0) AS DOUBLE) AS prior_sales,
    coalesce(p.bottles, 0) AS prior_bottles,
    CAST(coalesce(c.sales, 0) AS DOUBLE) AS current_sales,
    coalesce(c.bottles, 0) AS current_bottles,
    coalesce(p.bottles > 0 AND p.sales > 0 AND c.bottles > 0 AND c.sales > 0, FALSE)
        AS is_continuing
FROM current_window AS c
FULL OUTER JOIN prior_window AS p ON c.item_number = p.item_number;

-- UNION ALL branches take their column names from the first branch.
-- noqa: disable=AL03
CREATE OR REPLACE TABLE price_volume_mix AS
WITH continuing AS (
    SELECT
        sum(prior_bottles) AS q0,
        sum(current_bottles) AS q1,
        sum(prior_sales) AS s0,
        sum(current_sales) AS s1,
        sum(current_bottles * prior_sales / prior_bottles) AS q1_at_p0
    FROM pvm_sku
    WHERE is_continuing
),

totals AS (
    SELECT
        sum(prior_sales) AS prior_total,
        sum(current_sales) AS current_total,
        coalesce(sum(current_sales) FILTER (WHERE NOT is_continuing), 0) AS new_sales,
        coalesce(sum(prior_sales) FILTER (WHERE NOT is_continuing), 0) AS discontinued_sales
    FROM pvm_sku
),

steps AS (
    SELECT
        1 AS step_order,
        'Prior window sales' AS step,
        prior_total AS amount
    FROM totals
    UNION ALL
    SELECT
        2,
        'Volume',
        (q1 - q0) * s0 / q0
    FROM continuing
    UNION ALL
    SELECT
        3,
        'Mix',
        q1_at_p0 - q1 * s0 / q0
    FROM continuing
    UNION ALL
    SELECT
        4,
        'Price',
        s1 - q1_at_p0
    FROM continuing
    UNION ALL
    SELECT
        5,
        'New SKUs',
        new_sales
    FROM totals
    UNION ALL
    SELECT
        6,
        'Discontinued SKUs',
        -discontinued_sales
    FROM totals
    UNION ALL
    SELECT
        7,
        'Current window sales',
        current_total
    FROM totals
)

SELECT
    step_order,
    step,
    amount
FROM steps
ORDER BY step_order;
