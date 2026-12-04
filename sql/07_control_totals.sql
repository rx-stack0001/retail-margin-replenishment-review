/*
Purpose : Control totals that prove nothing was lost or double counted between layers.
Inputs  : stg_order_lines, order_lines, fact_order_lines
Outputs : control_totals (by year), monthly_raw_vs_clean (what a naive sum would report)
Check   : fact lines and sales equal clean lines and sales in every year (asserted by the pipeline)
*/
CREATE OR REPLACE TABLE control_totals AS
WITH raw_by_year AS (
    SELECT
        year(order_date) AS order_year,
        count(*) AS raw_lines,
        sum(sales_dollars) AS raw_sales
    FROM stg_order_lines
    GROUP BY order_year
),

clean_by_year AS (
    SELECT
        year(order_date) AS order_year,
        count(*) AS clean_lines,
        sum(sales_dollars) AS clean_sales
    FROM order_lines
    GROUP BY order_year
),

fact_by_year AS (
    SELECT
        year(order_date) AS order_year,
        count(*) AS fact_lines,
        sum(net_sales) AS fact_sales,
        sum(gross_margin) AS gross_margin,
        sum(bottles) AS bottles
    FROM fact_order_lines
    GROUP BY order_year
)

SELECT
    r.order_year,
    r.raw_lines,
    r.raw_sales,
    r.raw_lines - c.clean_lines AS duplicate_lines,
    r.raw_sales - c.clean_sales AS duplicate_sales,
    c.clean_lines,
    c.clean_sales,
    f.fact_lines,
    f.fact_sales,
    f.gross_margin,
    f.bottles,
    c.clean_lines = f.fact_lines AND c.clean_sales = f.fact_sales AS fact_ties_to_clean
FROM raw_by_year AS r
INNER JOIN clean_by_year AS c ON r.order_year = c.order_year
INNER JOIN fact_by_year AS f ON r.order_year = f.order_year
ORDER BY r.order_year;

CREATE OR REPLACE TABLE monthly_raw_vs_clean AS
WITH raw_by_month AS (
    SELECT
        CAST(date_trunc('month', order_date) AS DATE) AS month_start,
        count(*) AS raw_lines,
        sum(sales_dollars) AS raw_sales
    FROM stg_order_lines
    GROUP BY month_start
),

clean_by_month AS (
    SELECT
        CAST(date_trunc('month', order_date) AS DATE) AS month_start,
        count(*) AS clean_lines,
        sum(sales_dollars) AS clean_sales
    FROM order_lines
    GROUP BY month_start
)

SELECT
    r.month_start,
    r.raw_lines,
    c.clean_lines,
    r.raw_sales,
    c.clean_sales,
    r.raw_sales / nullif(c.clean_sales, 0) - 1 AS overstatement
FROM raw_by_month AS r
INNER JOIN clean_by_month AS c ON r.month_start = c.month_start
ORDER BY r.month_start;
