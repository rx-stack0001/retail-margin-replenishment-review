/*
Purpose : The fact table every analysis reads: one row per distinct order line.
Inputs  : order_lines, field_health_by_month, pricing_reference
Outputs : fact_order_lines
Measures:
  net_sales      invoice total the store paid the state (returns are negative)
  cost_of_goods  bottles x state cost where the price fields are healthy; otherwise imputed as
                 net_sales / (1 + observed markup), because Iowa applies one markup to almost
                 every line
  gross_margin   net_sales - cost_of_goods (the state's wholesale margin, not a retailer's)
  volume_liters  recomputed as bottles x bottle size; the reported field is truncated in some
                 months
*/
CREATE OR REPLACE TABLE fact_order_lines AS
SELECT
    o.line_hash AS order_line_key,
    o.invoice_id,
    o.order_date,
    CAST(date_trunc('month', o.order_date) AS DATE) AS order_month,
    CAST(date_trunc('week', o.order_date) AS DATE) AS order_week,
    o.store_number,
    o.item_number,
    coalesce(o.category_code, 'UNCLASSIFIED') AS category_code,
    o.vendor_number,
    o.pack,
    o.bottle_volume_ml,
    o.bottles,
    o.sales_dollars AS net_sales,
    o.bottles * o.bottle_volume_ml / 1000.0 AS volume_liters,
    o.is_return_invoice OR o.bottles <= 0 AS is_return,
    coalesce(o.bottles > 0 AND o.pack > 0 AND o.bottles % o.pack <> 0, FALSE) AS is_split_case,
    CASE
        WHEN h.is_price_reliable AND o.state_bottle_cost IS NOT NULL THEN 'reported'
        ELSE 'imputed'
    END AS cost_basis,
    CASE
        WHEN
            h.is_price_reliable AND o.state_bottle_cost IS NOT NULL
            THEN CAST(o.bottles * o.state_bottle_cost AS DOUBLE)
        ELSE CAST(o.sales_dollars AS DOUBLE) / (1 + r.observed_markup)
    END AS cost_of_goods,
    CAST(o.sales_dollars AS DOUBLE) - cost_of_goods AS gross_margin
FROM order_lines AS o
LEFT JOIN field_health_by_month AS h
    ON CAST(date_trunc('month', o.order_date) AS DATE) = h.order_month
CROSS JOIN pricing_reference AS r;
