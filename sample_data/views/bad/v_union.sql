-- planted: branch widths differ (LIN028) and COUNT(*) has no name (LIN024)
CREATE VIEW rpt.v_union_bad AS
SELECT region, COUNT(*) FROM sales.orders GROUP BY region
UNION ALL
SELECT region_code FROM ref.regions;
