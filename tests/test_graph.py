import os
import tempfile
import unittest

from tests.util import CAT, call, ids, run, run_many
from vlineage.graph import impact

CHAIN = [
    ("a.sql", "CREATE VIEW v1 AS SELECT x, y * 2 AS y2 FROM t WHERE z = 1;"),
    ("b.sql", "CREATE VIEW v2 AS SELECT x, y2 FROM v1;"),
    ("c.sql", "CREATE VIEW v3 AS SELECT v2.x, v2.y2 + 1 AS y3 FROM v2 JOIN t ON t.x = v2.x;"),
]


class GraphTests(unittest.TestCase):
    def test_view_on_view_transitive(self):
        g = run_many(CHAIN)
        self.assertEqual(ids(g), [])
        r = impact(g, "dbo.t.x")
        self.assertEqual([(c["column"], c["depth"]) for c in r["columns"]],
                         [("dbo.v1.x", 1), ("dbo.v2.x", 2), ("dbo.v3.x", 3)])
        self.assertEqual(r["columns"][2]["path"], ["dbo.v2.x", "dbo.v1.x", "dbo.t.x"])

    def test_cycle_lin030(self):
        g = run_many([("a.sql", "CREATE VIEW a AS SELECT b.k FROM b;"),
                      ("b.sql", "CREATE VIEW b AS SELECT t.k FROM t JOIN a ON a.k = t.k;")])
        self.assertEqual(ids(g), ["LIN030", "LIN030"])
        self.assertIn(("dbo.b.k", "dbo.a.k", "direct"), g.edges)  # edges are kept
        r = impact(g, "dbo.t.k")  # walk stops at visited nodes
        self.assertEqual([c["column"] for c in r["columns"]], ["dbo.b.k", "dbo.a.k"])

    def test_duplicate_view_lin031(self):
        g = run_many([("x/a.sql", "CREATE VIEW v AS SELECT p FROM t;"),
                      ("x/b.sql", "CREATE VIEW v AS SELECT q FROM t;")])
        self.assertEqual(ids(g), ["LIN031"])
        self.assertEqual(g.diagnostics[0].file, "x/b.sql")
        self.assertEqual([n for n, _ in g.views["dbo.v"].columns], ["p"])

    def test_unknown_source_lin032(self):
        sql = "CREATE VIEW sales.v AS SELECT l.a FROM sales.legacy l;"
        self.assertEqual(ids(run(sql, CAT)), ["LIN032"])
        self.assertEqual(ids(run(sql)), [])  # only with a catalog

    def test_impact_down_depth(self):
        r = impact(run_many(CHAIN), "dbo.t.y")
        self.assertEqual([(c["column"], c["depth"], c["kind"]) for c in r["columns"]],
                         [("dbo.v1.y2", 1, "derived"), ("dbo.v2.y2", 2, "derived"), ("dbo.v3.y3", 3, "derived")])

    def test_impact_up(self):
        r = impact(run_many(CHAIN), "dbo.v3.y3", "up")
        self.assertEqual([(c["column"], c["depth"]) for c in r["columns"]],
                         [("dbo.v2.y2", 1), ("dbo.v1.y2", 2), ("dbo.t.y", 3)])

    def test_filters_block(self):
        g = run_many(CHAIN)
        r = impact(g, "dbo.t.z")
        self.assertEqual(r["columns"], [])
        self.assertEqual(r["filters"], [{"view": "dbo.v1", "via": ["dbo.t.z"]}])
        # v3 has columns reached from t.x, so its filter use of t.x is not listed again
        r = impact(g, "dbo.t.x")
        self.assertEqual(r["filters"], [])

    def test_unknown_column_exits_2(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.sql")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(CHAIN[0][1])
            code, _, err = call(["impact", p, "--column", "t.nothing"])
            self.assertEqual(code, 2)
            self.assertIn("not in the graph", err)
            code, out, _ = call(["impact", p, "--column", "t.x"])
            self.assertEqual(code, 0)
            self.assertIn("depth 1  dbo.v1.x  <- dbo.t.x  [direct]", out)

    def test_shortest_depth_chosen(self):
        g = run_many([("a.sql", "CREATE VIEW m AS SELECT k FROM t;"),
                      ("b.sql", "CREATE VIEW n AS SELECT m.k AS via_m, t.k + 0 AS k2 FROM m JOIN t ON 1 = 1;"),
                      ("c.sql", "CREATE VIEW o AS SELECT k2 + via_m AS s FROM n;")])
        r = {c["column"]: c for c in impact(g, "dbo.t.k")["columns"]}
        self.assertEqual(r["dbo.n.via_m"]["depth"], 2)
        self.assertEqual(r["dbo.n.k2"]["depth"], 1)
        self.assertEqual(r["dbo.o.s"]["depth"], 2)
        self.assertEqual(r["dbo.o.s"]["path"], ["dbo.n.k2", "dbo.t.k"])


if __name__ == "__main__":
    unittest.main()
