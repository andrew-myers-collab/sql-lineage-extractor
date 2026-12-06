-- planted: SELECT * from a table that is not in the catalog (LIN032, LIN027)
CREATE VIEW sales.v_star AS
SELECT * FROM sales.legacy_orders;
