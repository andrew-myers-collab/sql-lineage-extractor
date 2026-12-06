-- planted: "region" is in both orders and customers (LIN020)
CREATE VIEW sales.v_ambiguous AS
SELECT o.order_id, region
FROM sales.orders o JOIN sales.customers c ON c.customer_id = o.customer_id
WHERE o.status = 'O';
