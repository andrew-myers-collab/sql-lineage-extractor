-- views/v_all_contacts.sql
CREATE VIEW rpt.v_all_contacts AS
WITH buyers AS (
  SELECT DISTINCT c.customer_id, c.name, c.email
  FROM sales.customers c
  JOIN sales.orders o ON o.customer_id = c.customer_id
  WHERE o.status = 'S'
)
SELECT customer_id, name, email, 'CUSTOMER' AS contact_type FROM sales.customers
UNION ALL
SELECT customer_id, name, email, 'BUYER' FROM buyers;
