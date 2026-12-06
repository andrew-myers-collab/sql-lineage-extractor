-- views/v_region_sales.sql
CREATE OR REPLACE VIEW rpt.v_region_sales AS
SELECT r.region_name,
       COUNT(t.order_id) AS order_count,
       SUM(t.total_amount) AS total_amount,
       CASE WHEN SUM(t.total_amount) >= 10000 THEN 'HIGH' ELSE 'NORMAL' END AS sales_band
FROM sales.v_order_totals t
LEFT JOIN ref.regions r ON r.region_code = t.region
GROUP BY r.region_name;
