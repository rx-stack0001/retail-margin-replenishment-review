/*
Purpose : Remove exact duplicate lines, keeping the first copy in file order.
Inputs  : stg_order_lines
Outputs : order_lines (temporary; one row per distinct line), duplicate_lines_by_file
Check   : rows(order_lines) + duplicates = rows(stg_order_lines) (asserted by the pipeline)
*/
CREATE OR REPLACE TEMP TABLE order_lines AS
SELECT *
FROM stg_order_lines
QUALIFY row_number() OVER (PARTITION BY line_hash ORDER BY source_file, raw_row_id) = 1;

-- Every staged row that did not survive is a duplicate; group them by the file they came from and
-- record whether the copy that was kept sits in another export file (an overlapping part).
CREATE OR REPLACE TABLE duplicate_lines_by_file AS
WITH dropped AS (
    SELECT
        s.source_file,
        s.line_hash,
        s.sales_dollars,
        s.order_date
    FROM stg_order_lines AS s
    ANTI JOIN order_lines AS o ON s.raw_row_id = o.raw_row_id
)

SELECT
    d.source_file,
    count(*) AS duplicate_rows,
    count(*) FILTER (WHERE k.source_file <> d.source_file) AS repeated_from_other_files,
    sum(d.sales_dollars) AS duplicate_sales,
    min(d.order_date) AS first_order_date,
    max(d.order_date) AS last_order_date
FROM dropped AS d
INNER JOIN order_lines AS k ON d.line_hash = k.line_hash
GROUP BY d.source_file
ORDER BY d.source_file;
