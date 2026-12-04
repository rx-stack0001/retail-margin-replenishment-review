/*
Purpose : SKU scorecard for the trailing window, with Pareto (ABC) classes on gross margin.
Inputs  : fact_order_lines, dim_item, dim_category, dim_vendor
          variables ttm_start, ttm_end, abc_a_share, abc_b_share
Outputs : sku_performance
Flag    : is_one_off_purchase marks single-barrel store picks (one_off_item_pattern), which are
          bought once by design and so are kept out of delisting candidates.
Rule    : a SKU is class A while the cumulative margin share before it is below abc_a_share,
          class B while it is below abc_b_share, otherwise class C. A SKU with zero or negative
          margin (net returns) is always class C.
*/
CREATE OR REPLACE TABLE sku_performance AS
WITH sku AS (
    SELECT
        item_number,
        sum(net_sales) AS net_sales,
        sum(cost_of_goods) AS cost_of_goods,
        sum(gross_margin) AS gross_margin,
        coalesce(sum(gross_margin) FILTER (WHERE cost_basis = 'imputed'), 0) AS imputed_margin,
        sum(bottles) AS bottles,
        sum(volume_liters) AS volume_liters,
        count(*) FILTER (WHERE NOT is_return) AS order_lines,
        count(*) FILTER (WHERE is_split_case AND NOT is_return) AS split_case_lines,
        count(DISTINCT store_number) FILTER (WHERE NOT is_return) AS stores_ordering,
        count(DISTINCT order_week) FILTER (WHERE NOT is_return) AS weeks_with_orders
    FROM fact_order_lines
    WHERE order_date BETWEEN getvariable('ttm_start') AND getvariable('ttm_end')
    GROUP BY item_number
),

ranked AS (
    SELECT
        *,
        row_number() OVER (ORDER BY gross_margin DESC, item_number ASC) AS margin_rank,
        count(*) OVER () AS sku_count,
        sum(greatest(gross_margin, 0)) OVER () AS total_positive_margin,
        sum(greatest(gross_margin, 0)) OVER (
            ORDER BY gross_margin DESC, item_number ASC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cumulative_margin
    FROM sku
)

SELECT
    r.item_number,
    i.item_description,
    i.bottle_volume_ml,
    i.pack,
    c.category_group,
    c.category_name,
    v.vendor_name,
    r.net_sales,
    r.cost_of_goods,
    r.gross_margin,
    r.imputed_margin,
    r.gross_margin / nullif(r.net_sales, 0) AS margin_rate,
    r.bottles,
    r.volume_liters,
    r.order_lines,
    r.split_case_lines,
    r.stores_ordering,
    r.weeks_with_orders,
    r.margin_rank,
    r.margin_rank / r.sku_count AS cumulative_sku_share,
    r.cumulative_margin / r.total_positive_margin AS cumulative_margin_share,
    CASE
        WHEN r.gross_margin <= 0 THEN 'C'
        WHEN
            (r.cumulative_margin - r.gross_margin) / r.total_positive_margin
            < getvariable('abc_a_share')
            THEN 'A'
        WHEN
            (r.cumulative_margin - r.gross_margin) / r.total_positive_margin
            < getvariable('abc_b_share')
            THEN 'B'
        ELSE 'C'
    END AS abc_class,
    coalesce(
        regexp_matches(i.item_description, getvariable('one_off_item_pattern'), 'i'), FALSE
    ) AS is_one_off_purchase
FROM ranked AS r
LEFT JOIN dim_item AS i ON r.item_number = i.item_number
LEFT JOIN dim_category AS c ON i.category_code = c.category_code
LEFT JOIN dim_vendor AS v ON i.vendor_number = v.vendor_number
ORDER BY r.margin_rank;
