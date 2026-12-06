import json
import os
import tempfile
import unittest

from tests.util import call, run, run_many
from vlineage import mermaid, report

FILES = [
    ("a.sql", "CREATE VIEW s.v1 AS SELECT x, y + 1 AS y1 FROM s.t WHERE z = 1;"),
    ("b.sql", "CREATE VIEW s.v2 AS SELECT x FROM s.v1;"),
    ("c.sql", "CREATE VIEW s.other AS SELECT q FROM s.u;"),
]


class OutputTests(unittest.TestCase):
    def test_json_sorted_and_stable(self):
        g = run_many(FILES)
        text = report.to_json(g)
        self.assertEqual(text, report.to_json(run_many(FILES)))
        data = json.loads(text)
        self.assertEqual(data["schema"], "vlineage/1")
        self.assertEqual([v["name"] for v in data["views"]], ["s.other", "s.v1", "s.v2"])
        edges = [(e["from"], e["to"], e["kind"]) for e in data["edges"]]
        self.assertEqual(edges, sorted(edges))
        self.assertIn(("s.t.z", "s.v1.*", "filter"), edges)
        self.assertEqual(list(data), sorted(data))  # keys sorted
        self.assertEqual(list(data["views"][1]), sorted(data["views"][1]))

    def test_mermaid_node_ids_stable(self):
        text, n_nodes, n_edges = mermaid.render(run_many(FILES))
        self.assertEqual(text, mermaid.render(run_many(list(reversed(FILES))))[0])
        lines = text.splitlines()
        self.assertEqual(lines[0], "flowchart LR")
        self.assertIn('  subgraph s1["s.other"]', lines)
        self.assertIn('    n1["q"]', lines)          # s.other.q sorts first
        self.assertIn("  n3 -.-> n6", lines)          # s.t.y -> s.v1.y1 (derived)
        self.assertNotIn("filter", text)              # filter edges only with --filters
        self.assertEqual((n_nodes, n_edges), (7, 4))
        self.assertIn("-. filter .->", mermaid.render(run_many(FILES), filters=True)[0])

    def test_quote_escape(self):
        g = run('CREATE VIEW v AS SELECT "say ""hi""" FROM t')
        text = mermaid.render(g)[0]
        self.assertIn('["say #quot;hi#quot;"]', text)
        self.assertEqual(text.count('"'), text.count("[") * 2)  # every label has one pair of quotes

    def test_view_closure(self):
        with tempfile.TemporaryDirectory() as d:
            for name, sql in FILES:
                with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                    fh.write(sql)
            code, out, _ = call(["extract", d, "--view", "s.v2", "--default-schema", "s"])
            self.assertEqual(code, 0)
            self.assertEqual([v["name"] for v in json.loads(out)["views"]], ["s.v1", "s.v2"])
            code, out, _ = call(["extract", d, "--view", "v2", "--default-schema", "s", "--format", "mermaid"])
            self.assertNotIn("other", out)
            self.assertIn('subgraph s1["s.t"]', out)

    def test_text_diagnostic_format(self):
        sql = "\n" * 12 + "CREATE VIEW sales.v_summary AS SELECT\n" + " " * 8 + \
              "region FROM sales.orders o JOIN sales.customers c ON 1 = 1;"
        g = run(sql, {"sales.orders": ["region"], "sales.customers": ["region"]}, file="views/sales_summary.sql")
        self.assertEqual([report.format_diag(d) for d in g.diagnostics],
                         ['views/sales_summary.sql:14:9: LIN020 ERROR ambiguous column "region" (orders, customers)'])


if __name__ == "__main__":
    unittest.main()
