CREATE VIEW sales.v_broken AS
SELECT order_id, amount  -- planted: the FROM clause is missing (LIN001)
;
UPDATE sales.orders SET amount = 0;
