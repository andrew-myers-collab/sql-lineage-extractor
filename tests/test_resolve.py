import unittest

from tests.util import CAT, cols, ids, run


class ResolveTests(unittest.TestCase):
    def test_qualified(self):
        g = run("CREATE VIEW sales.v AS SELECT o.amount, sales.orders.region FROM sales.orders o "
                "JOIN sales.orders ON 1 = 1", CAT)
        self.assertEqual(ids(g), [])
        self.assertEqual(cols(g, "sales.v")["amount"], [("sales.orders.amount", "direct")])
        self.assertEqual(cols(g, "sales.v")["region"], [("sales.orders.region", "direct")])

    def test_unqualified_one_source(self):
        g = run("CREATE VIEW v AS SELECT whatever FROM legacy")  # no catalog: single source binds
        self.assertEqual(ids(g), [])
        self.assertEqual(cols(g, "dbo.v")["whatever"], [("dbo.legacy.whatever", "direct")])

    def test_ambiguous_lin020(self):
        g = run("CREATE VIEW sales.v AS SELECT region FROM sales.orders o "
                "JOIN sales.customers c ON c.customer_id = o.customer_id", CAT)
        self.assertEqual(ids(g), ["LIN020"])
        self.assertEqual(g.diagnostics[0].message, 'ambiguous column "region" (orders, customers)')
        self.assertEqual(cols(g, "sales.v")["region"], [])  # no silent pick

    def test_unknown_qualifier_lin021(self):
        g = run("CREATE VIEW sales.v AS SELECT x.amount FROM sales.orders o", CAT)
        self.assertEqual(ids(g), ["LIN021"])
        self.assertIn('"x"', g.diagnostics[0].message)

    def test_unknown_column_lin022(self):
        g = run("CREATE VIEW sales.v AS SELECT nothing FROM sales.orders o "
                "JOIN sales.customers c ON c.customer_id = o.customer_id", CAT)
        self.assertEqual(ids(g), ["LIN022"])
        g = run("CREATE VIEW sales.v AS SELECT o.nothing FROM sales.orders o", CAT)
        self.assertEqual(ids(g), ["LIN022"])

    def test_unresolved_lin023(self):
        g = run("CREATE VIEW sales.v AS SELECT mystery FROM sales.orders o JOIN sales.legacy l ON 1 = 1",
                {"sales.orders": ["order_id"]})
        self.assertEqual(ids(g), ["LIN023", "LIN032"])
        lin023 = [d for d in g.diagnostics if d.id == "LIN023"][0]
        self.assertEqual(lin023.severity, "WARN")
        self.assertEqual(cols(g, "sales.v")["mystery"], [("?.mystery", "direct")])

    def test_output_names_and_lin024(self):
        g = run("CREATE VIEW v AS SELECT a, b AS bee, a + 1, CAST(a AS INT) FROM t")
        self.assertEqual([n for n, _ in g.views["dbo.v"].columns], ["a", "bee", "expr_3", "expr_4"])
        self.assertEqual(ids(g), ["LIN024", "LIN024"])
        g = run("CREATE VIEW v (p, q) AS SELECT a + 1, b FROM t")  # column list wins, no warning
        self.assertEqual([n for n, _ in g.views["dbo.v"].columns], ["p", "q"])
        self.assertEqual(ids(g), [])

    def test_column_list_length_lin025(self):
        g = run("CREATE VIEW v (p, q, r) AS SELECT a, b FROM t")
        self.assertEqual(ids(g), ["LIN025"])

    def test_duplicate_output_lin026(self):
        g = run("CREATE VIEW v AS SELECT a, b AS a FROM t")
        self.assertEqual(ids(g), ["LIN026"])

    def test_star_expand(self):
        g = run("CREATE VIEW sales.v AS SELECT * FROM ref.regions", CAT)
        self.assertEqual([n for n, _ in g.views["sales.v"].columns], ["region_code", "region_name"])
        g = run("CREATE VIEW sales.v AS SELECT c.*, o.order_id FROM sales.customers c "
                "JOIN sales.orders o ON o.customer_id = c.customer_id", CAT)
        self.assertEqual([n for n, _ in g.views["sales.v"].columns],
                         ["customer_id", "name", "email", "phone", "region", "order_id"])
        self.assertEqual(ids(g), [])

    def test_star_unknown_lin027(self):
        g = run("CREATE VIEW v AS SELECT * FROM t")
        self.assertEqual(ids(g), ["LIN027"])
        self.assertIsNone(g.views["dbo.v"].columns)

    def test_union_width_lin028(self):
        g = run("CREATE VIEW v AS SELECT a, b FROM t UNION ALL SELECT c FROM u")
        self.assertEqual(ids(g), ["LIN028"])
        g = run("CREATE VIEW v AS SELECT a FROM t UNION SELECT c FROM u")
        self.assertEqual(cols(g, "dbo.v")["a"], [("dbo.t.a", "direct"), ("dbo.u.c", "direct")])

    def test_direct_vs_derived(self):
        g = run("CREATE VIEW v AS WITH c AS (SELECT a, a * 2 AS a2 FROM t) "
                "SELECT a, CAST(a AS INT) AS ca, UPPER(a) AS ua, a2, 'lit' AS lit, "
                "CASE WHEN a > 0 THEN 1 END AS k FROM c")
        c = cols(g, "dbo.v")
        self.assertEqual(c["a"], [("dbo.t.a", "direct")])
        self.assertEqual(c["ca"], [("dbo.t.a", "direct")])
        self.assertEqual(c["ua"], [("dbo.t.a", "derived")])
        self.assertEqual(c["a2"], [("dbo.t.a", "derived")])  # derived inside the CTE stays derived
        self.assertEqual(c["lit"], [])
        self.assertEqual(c["k"], [("dbo.t.a", "derived")])

    def test_filter_edges(self):
        g = run("CREATE VIEW v AS WITH c AS (SELECT a, f FROM t WHERE w = 1) "
                "SELECT c.a, SUM(u.x) AS s FROM c JOIN u ON u.k = c.a WHERE c.f > 0 "
                "GROUP BY c.a HAVING SUM(u.h) > 1 ORDER BY c.a, u.ordered")
        self.assertEqual(sorted(g.views["dbo.v"].filters),
                         ["dbo.t.a", "dbo.t.f", "dbo.t.w", "dbo.u.h", "dbo.u.k"])
        filt = [e for e in g.edges if e[2] == "filter"]
        self.assertTrue(all(t == "dbo.v.*" for _, t, _ in filt))
        self.assertNotIn("dbo.u.ordered", {f for f, _, _ in filt})


if __name__ == "__main__":
    unittest.main()
