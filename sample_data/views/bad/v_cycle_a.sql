-- planted: v_cycle_a and v_cycle_b use each other (LIN030)
CREATE VIEW sales.v_cycle_a AS
SELECT b.order_id, b.amount FROM sales.v_cycle_b b;
