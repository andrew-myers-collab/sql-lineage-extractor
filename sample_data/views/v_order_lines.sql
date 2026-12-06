-- views/v_order_lines.sql
CREATE VIEW sales.v_order_lines AS
SELECT o.order_id, o.region, l.qty * l.unit_price AS line_amount
FROM sales.orders o JOIN sales.order_lines l ON l.order_id = o.order_id
WHERE o.status <> 'X';
