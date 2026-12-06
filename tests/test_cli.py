import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.util import call
from vlineage import graph as g
from vlineage import sampledata

ROOT = Path(__file__).resolve().parent.parent


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        sampledata.write(cls.dir)
        cls.views = cls.dir / "views"
        cls.catalog = str(cls.dir / "catalog.json")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_exit_0_clean(self):
        clean = [str(p) for p in sorted(self.views.glob("*.sql"))]  # top level only, no bad/
        code, out, _ = call(["extract", *clean, "--catalog", self.catalog, "--format", "text"])
        self.assertEqual(code, 0, out)
        self.assertIn("Parsed 5 statements in 5 files: 5 views, 0 skipped, 0 parse errors", out)

    def test_exit_1_errors(self):
        code, out, err = call(["extract", str(self.views), "--catalog", self.catalog])
        self.assertEqual(code, 1)
        self.assertIn("LIN020 ERROR", err)

    def test_exit_2_usage(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(call(["extract", empty])[0], 2)          # no .sql file
        self.assertEqual(call(["extract"])[0], 2)                      # missing PATH
        self.assertEqual(call(["extract", str(self.views), "--format", "dot"])[0], 2)
        self.assertEqual(call(["extract", str(self.views), "--view", "no.such"])[0], 2)

    def test_generator_deterministic(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            sampledata.write(a)
            code, _, _ = call(["sample-data", "--out", b])
            self.assertEqual(code, 0)
            fa = sorted(p.relative_to(a).as_posix() for p in Path(a).rglob("*") if p.is_file())
            fb = sorted(p.relative_to(b).as_posix() for p in Path(b).rglob("*") if p.is_file())
            self.assertEqual(fa, fb)
            self.assertEqual(len([f for f in fa if f.endswith(".sql")]), 11)
            for rel in fa:
                self.assertEqual((Path(a) / rel).read_text(encoding="utf-8"),
                                 (Path(b) / rel).read_text(encoding="utf-8"))

    def test_committed_samples_match_generator(self):
        for p in self.dir.rglob("*"):
            if p.is_file():
                committed = ROOT / "sample_data" / p.relative_to(self.dir)
                self.assertEqual(committed.read_text(encoding="utf-8"), p.read_text(encoding="utf-8"), str(p))

    def test_planted(self):
        graph = g.load([self.views], self.catalog)
        self.assertEqual(graph.stats, {"files": 11, "statements": 12, "views": 10,
                                       "skipped": 1, "parse_errors": 1})
        got = sorted((d.id, d.file) for d in graph.diagnostics)
        self.assertEqual(got, [
            ("LIN001", "bad/v_broken.sql"),
            ("LIN002", "bad/v_broken.sql"),
            ("LIN020", "bad/v_ambiguous.sql"),
            ("LIN024", "bad/v_union.sql"),
            ("LIN027", "bad/v_star.sql"),
            ("LIN028", "bad/v_union.sql"),
            ("LIN030", "bad/v_cycle_a.sql"),
            ("LIN030", "bad/v_cycle_b.sql"),
            ("LIN032", "bad/v_star.sql"),
        ])
        lin001 = [d for d in graph.diagnostics if d.id == "LIN001"][0]
        self.assertEqual((lin001.line, lin001.col, lin001.message), (3, 1, "expected FROM, found ';'"))

        up = g.impact(graph, "sales.order_lines.unit_price")
        self.assertEqual([c["column"] for c in up["columns"]], [
            "sales.v_order_lines.line_amount",
            "sales.v_order_totals.total_amount",
            "rpt.v_region_sales.sales_band",
            "rpt.v_region_sales.total_amount",
        ])
        self.assertEqual(len({g.object_of(c["column"]) for c in up["columns"]}), 3)

        st = g.impact(graph, "sales.orders.status")
        self.assertEqual(st["columns"], [])
        self.assertEqual([f["view"] for f in st["filters"]],
                         ["rpt.v_all_contacts", "sales.v_ambiguous", "sales.v_order_lines"])

    def test_demo_runs(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        res = subprocess.run([sys.executable, "demo.py"], cwd=ROOT, capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = res.stdout.splitlines()
        self.assertEqual(lines[0], "Parsed 12 statements in 11 files: 10 views, 1 skipped, 1 parse error")
        self.assertEqual(lines[1], "LIN001 ERROR bad/v_broken.sql:3:1 expected FROM, found ';'")
        self.assertEqual(sum(1 for ln in lines if ln.startswith("LIN")), 9)
        self.assertTrue(lines[-1].startswith("Mermaid for rpt.v_region_sales written to "))


if __name__ == "__main__":
    unittest.main()
