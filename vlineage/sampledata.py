"""Write the synthetic "Acme Demo Retail" sample: a catalog and 11 view files."""
import json
from pathlib import Path

CATALOG = {"tables": {
    "sales.orders": ["order_id", "customer_id", "order_date", "amount", "region", "status"],
    "sales.order_lines": ["order_id", "line_no", "sku", "qty", "unit_price"],
    "sales.customers": ["customer_id", "name", "email", "phone", "region"],
    "ref.regions": ["region_code", "region_name"],
}}

FILES = {
    "v_order_lines.sql": """\
-- views/v_order_lines.sql
CREATE VIEW sales.v_order_lines AS
SELECT o.order_id, o.region, l.qty * l.unit_price AS line_amount
FROM sales.orders o JOIN sales.order_lines l ON l.order_id = o.order_id
WHERE o.status <> 'X';
""",
    "v_order_totals.sql": """\
-- views/v_order_totals.sql
CREATE VIEW sales.v_order_totals AS
SELECT order_id, region, SUM(line_amount) AS total_amount, COUNT(*) AS line_count
FROM sales.v_order_lines
GROUP BY order_id, region;
""",
    "v_region_sales.sql": """\
-- views/v_region_sales.sql
CREATE OR REPLACE VIEW rpt.v_region_sales AS
SELECT r.region_name,
       COUNT(t.order_id) AS order_count,
       SUM(t.total_amount) AS total_amount,
       CASE WHEN SUM(t.total_amount) >= 10000 THEN 'HIGH' ELSE 'NORMAL' END AS sales_band
FROM sales.v_order_totals t
LEFT JOIN ref.regions r ON r.region_code = t.region
GROUP BY r.region_name;
""",
    "v_region_rank.sql": """\
-- views/v_region_rank.sql
CREATE VIEW rpt.v_region_rank AS
WITH s AS (
  SELECT region_name, order_count FROM rpt.v_region_sales
)
SELECT region_name, order_count,
       RANK() OVER (ORDER BY order_count DESC) AS order_rank
FROM s;
""",
    "v_all_contacts.sql": """\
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
""",
    "bad/v_ambiguous.sql": """\
-- planted: "region" is in both orders and customers (LIN020)
CREATE VIEW sales.v_ambiguous AS
SELECT o.order_id, region
FROM sales.orders o JOIN sales.customers c ON c.customer_id = o.customer_id
WHERE o.status = 'O';
""",
    "bad/v_star.sql": """\
-- planted: SELECT * from a table that is not in the catalog (LIN032, LIN027)
CREATE VIEW sales.v_star AS
SELECT * FROM sales.legacy_orders;
""",
    "bad/v_broken.sql": """\
CREATE VIEW sales.v_broken AS
SELECT order_id, amount  -- planted: the FROM clause is missing (LIN001)
;
UPDATE sales.orders SET amount = 0;
""",
    "bad/v_cycle_a.sql": """\
-- planted: v_cycle_a and v_cycle_b use each other (LIN030)
CREATE VIEW sales.v_cycle_a AS
SELECT b.order_id, b.amount FROM sales.v_cycle_b b;
""",
    "bad/v_cycle_b.sql": """\
-- planted: v_cycle_a and v_cycle_b use each other (LIN030)
CREATE VIEW sales.v_cycle_b AS
SELECT o.order_id, o.amount
FROM sales.orders o JOIN sales.v_cycle_a a ON a.order_id = o.order_id;
""",
    "bad/v_union.sql": """\
-- planted: branch widths differ (LIN028) and COUNT(*) has no name (LIN024)
CREATE VIEW rpt.v_union_bad AS
SELECT region, COUNT(*) FROM sales.orders GROUP BY region
UNION ALL
SELECT region_code FROM ref.regions;
""",
}


def write(out_dir):
    """Write catalog.json and views/ under out_dir. Return the out_dir Path."""
    out = Path(out_dir)
    (out / "views" / "bad").mkdir(parents=True, exist_ok=True)
    with open(out / "catalog.json", "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(CATALOG, indent=2, sort_keys=True) + "\n")
    for rel, text in FILES.items():
        with open(out / "views" / rel, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    return out
