-- planted: v_cycle_a and v_cycle_b use each other (LIN030)
CREATE VIEW sales.v_cycle_b AS
SELECT o.order_id, o.amount
FROM sales.orders o JOIN sales.v_cycle_a a ON a.order_id = o.order_id;
