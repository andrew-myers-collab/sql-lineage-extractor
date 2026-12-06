-- views/v_order_totals.sql
CREATE VIEW sales.v_order_totals AS
SELECT order_id, region, SUM(line_amount) AS total_amount, COUNT(*) AS line_count
FROM sales.v_order_lines
GROUP BY order_id, region;
