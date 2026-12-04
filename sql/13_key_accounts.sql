/*
Purpose : Key-account view: chains ranked by trailing-window sales, with year-over-year growth.
Inputs  : fact_order_lines, dim_store; variables ttm_start, ttm_end, prior_ttm_start, prior_ttm_end
Outputs : key_accounts
Note    : chains come from seeds/chains.csv patterns on each store's latest name.
*/
CREATE OR REPLACE TABLE key_accounts AS
WITH current_window AS (
    SELECT
        s.chain,
        sum(f.net_sales) AS net_sales,
        count(DISTINCT f.store_number) AS stores
    FROM fact_order_lines AS f
    INNER JOIN dim_store AS s ON f.store_number = s.store_number
    WHERE f.order_date BETWEEN getvariable('ttm_start') AND getvariable('ttm_end')
    GROUP BY s.chain
),

prior_window AS (
    SELECT
        s.chain,
        sum(f.net_sales) AS net_sales
    FROM fact_order_lines AS f
    INNER JOIN dim_store AS s ON f.store_number = s.store_number
    WHERE f.order_date BETWEEN getvariable('prior_ttm_start') AND getvariable('prior_ttm_end')
    GROUP BY s.chain
)

SELECT
    c.chain,
    c.stores,
    c.net_sales,
    p.net_sales AS prior_net_sales,
    c.net_sales / sum(c.net_sales) OVER () AS share_of_sales,
    c.net_sales / nullif(p.net_sales, 0) - 1 AS growth
FROM current_window AS c
LEFT JOIN prior_window AS p ON c.chain = p.chain
ORDER BY c.net_sales DESC;
