/*
Purpose : Delisting candidates: class-C SKUs that few stores order in few weeks.
Inputs  : sku_performance; variables long_tail_max_stores, long_tail_max_weeks,
          long_tail_excluded_groups (single-barrel picks are excluded via is_one_off_purchase)
Outputs : long_tail_candidates, long_tail_summary
Note    : groups listed in long_tail_excluded_groups (gift packs, special orders) are slow by
          design and are never candidates. Substitution scenarios are applied in Python and Excel.
*/
CREATE OR REPLACE TABLE long_tail_candidates AS
SELECT *
FROM sku_performance
WHERE
    abc_class = 'C'
    AND stores_ordering <= getvariable('long_tail_max_stores')
    AND weeks_with_orders <= getvariable('long_tail_max_weeks')
    AND NOT list_contains(getvariable('long_tail_excluded_groups'), category_group)
    AND NOT is_one_off_purchase
ORDER BY gross_margin DESC;

CREATE OR REPLACE TABLE long_tail_summary AS
WITH portfolio AS (
    SELECT
        count(*) AS skus,
        sum(gross_margin) AS gross_margin,
        sum(net_sales) AS net_sales,
        sum(order_lines) AS order_lines,
        sum(split_case_lines) AS split_case_lines
    FROM sku_performance
)

SELECT
    p.skus AS portfolio_skus,
    count(c.item_number) AS candidate_skus,
    count(c.item_number) / p.skus AS candidate_sku_share,
    coalesce(sum(c.gross_margin), 0) AS margin_at_risk,
    coalesce(sum(c.gross_margin), 0) / p.gross_margin AS margin_at_risk_share,
    coalesce(sum(c.net_sales), 0) AS sales_at_risk,
    coalesce(sum(c.order_lines), 0) AS candidate_order_lines,
    coalesce(sum(c.order_lines), 0) / p.order_lines AS order_line_share,
    coalesce(sum(c.split_case_lines), 0) AS candidate_split_case_lines,
    coalesce(sum(c.bottles), 0) AS candidate_bottles
FROM portfolio AS p
LEFT JOIN long_tail_candidates AS c ON TRUE
GROUP BY p.skus, p.gross_margin, p.order_lines;
