-- views/v_region_rank.sql
CREATE VIEW rpt.v_region_rank AS
WITH s AS (
  SELECT region_name, order_count FROM rpt.v_region_sales
)
SELECT region_name, order_count,
       RANK() OVER (ORDER BY order_count DESC) AS order_rank
FROM s;
