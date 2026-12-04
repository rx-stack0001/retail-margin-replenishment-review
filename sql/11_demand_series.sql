/*
Purpose : Monthly demand series for forecasting, by category group and in total.
Inputs  : fact_order_lines, dim_category; variable last_complete_month
Outputs : monthly_category_sales
Rule    : a month is used only once it is complete, so a partial current month never looks like
          a collapse in demand.
*/
CREATE OR REPLACE TABLE monthly_category_sales AS
WITH by_group AS (
    SELECT
        f.order_month AS month_start,
        c.category_group,
        sum(f.net_sales) AS net_sales,
        sum(f.bottles) AS bottles,
        sum(f.volume_liters) AS volume_liters,
        count(*) AS order_lines
    FROM fact_order_lines AS f
    INNER JOIN dim_category AS c ON f.category_code = c.category_code
    WHERE f.order_month <= getvariable('last_complete_month')
    GROUP BY f.order_month, c.category_group
)

SELECT
    month_start,
    category_group,
    net_sales,
    bottles,
    volume_liters,
    order_lines
FROM by_group
UNION ALL
SELECT
    month_start,
    'All categories' AS category_group,
    sum(net_sales) AS net_sales,
    sum(bottles) AS bottles,
    sum(volume_liters) AS volume_liters,
    sum(order_lines) AS order_lines
FROM by_group
GROUP BY month_start
ORDER BY category_group, month_start;
