/*
Purpose : How steadily stores order each category, and the weekly demand behind the
          reorder-point policy for class-A SKUs.
Inputs  : fact_order_lines, dim_category, dim_date, sku_performance; variables ttm_start, ttm_end
Outputs : analysis_weeks, store_category_volatility, category_volatility, sku_demand_stats
Rule    : only full Monday-to-Sunday weeks inside the window count. Weeks with no orders count
          as zero, so a store that orders every other week shows high variability. Returns are
          left out.
*/
CREATE OR REPLACE TABLE analysis_weeks AS
SELECT DISTINCT week_start
FROM dim_date
WHERE
    week_start >= getvariable('ttm_start')
    AND week_start + 6 <= getvariable('ttm_end')
ORDER BY week_start;

CREATE OR REPLACE TABLE store_category_volatility AS
WITH weekly AS (
    SELECT
        f.store_number,
        c.category_group,
        f.order_week AS week_start,
        sum(f.bottles) AS bottles
    FROM fact_order_lines AS f
    INNER JOIN dim_category AS c ON f.category_code = c.category_code
    WHERE
        NOT f.is_return
        AND f.order_week IN (SELECT w.week_start FROM analysis_weeks AS w)
    GROUP BY f.store_number, c.category_group, f.order_week
),

segments AS (
    SELECT DISTINCT
        store_number,
        category_group
    FROM weekly
),

grid AS (
    SELECT
        s.store_number,
        s.category_group,
        w.week_start,
        coalesce(wk.bottles, 0) AS bottles
    FROM segments AS s
    CROSS JOIN analysis_weeks AS w
    LEFT JOIN weekly AS wk
        ON
            s.store_number = wk.store_number
            AND s.category_group = wk.category_group
            AND w.week_start = wk.week_start
)

SELECT
    store_number,
    category_group,
    count(*) AS weeks_in_window,
    count(*) FILTER (WHERE bottles > 0) AS weeks_with_orders,
    sum(bottles) AS bottles,
    avg(bottles) AS mean_weekly_bottles,
    stddev_pop(bottles) AS sd_weekly_bottles,
    stddev_pop(bottles) / nullif(avg(bottles), 0) AS cv_weekly_bottles
FROM grid
GROUP BY store_number, category_group;

CREATE OR REPLACE TABLE category_volatility AS
WITH line_counts AS (
    SELECT
        c.category_group,
        count(*) AS order_lines,
        count(*) FILTER (WHERE f.is_split_case) AS split_case_lines
    FROM fact_order_lines AS f
    INNER JOIN dim_category AS c ON f.category_code = c.category_code
    WHERE
        NOT f.is_return
        AND f.order_date BETWEEN getvariable('ttm_start') AND getvariable('ttm_end')
    GROUP BY c.category_group
)

SELECT
    v.category_group,
    count(*) AS store_segments,
    sum(v.bottles) AS bottles,
    median(v.cv_weekly_bottles) AS median_cv,
    avg(CASE WHEN v.cv_weekly_bottles > 1 THEN 1.0 ELSE 0.0 END) AS share_segments_cv_above_1,
    median(v.weeks_with_orders) AS median_weeks_with_orders,
    l.order_lines,
    l.split_case_lines,
    l.split_case_lines / l.order_lines AS split_case_share
FROM store_category_volatility AS v
INNER JOIN line_counts AS l ON v.category_group = l.category_group
GROUP BY v.category_group, l.order_lines, l.split_case_lines
ORDER BY bottles DESC;

CREATE OR REPLACE TABLE sku_demand_stats AS
WITH a_skus AS (
    SELECT item_number
    FROM sku_performance
    WHERE abc_class = 'A'
),

weekly AS (
    SELECT
        f.item_number,
        f.order_week AS week_start,
        sum(f.bottles) AS bottles
    FROM fact_order_lines AS f
    WHERE
        NOT f.is_return
        AND f.item_number IN (SELECT a.item_number FROM a_skus AS a)
        AND f.order_week IN (SELECT w.week_start FROM analysis_weeks AS w)
    GROUP BY f.item_number, f.order_week
),

grid AS (
    SELECT
        a.item_number,
        w.week_start,
        coalesce(wk.bottles, 0) AS bottles
    FROM a_skus AS a
    CROSS JOIN analysis_weeks AS w
    LEFT JOIN weekly AS wk
        ON a.item_number = wk.item_number AND w.week_start = wk.week_start
),

stats AS (
    SELECT
        item_number,
        count(*) AS weeks_in_window,
        avg(bottles) AS mean_weekly_bottles,
        stddev_samp(bottles) AS sd_weekly_bottles
    FROM grid
    GROUP BY item_number
)

SELECT
    s.item_number,
    p.item_description,
    p.bottle_volume_ml,
    p.category_group,
    p.margin_rank,
    s.weeks_in_window,
    s.mean_weekly_bottles,
    s.sd_weekly_bottles,
    p.cost_of_goods / nullif(p.bottles, 0) AS unit_cost
FROM stats AS s
INNER JOIN sku_performance AS p ON s.item_number = p.item_number
ORDER BY p.margin_rank;
