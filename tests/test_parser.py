import unittest

from tests.util import pv
from vlineage.lexer import split_statements, tokenize
from vlineage.parser import (Case, Cast, ColRef, Func, Op, ParseError, SubquerySource,
                             TableSource, parse_view, walk)


def ops(expr):
    """All Op names in an expression tree."""
    out = []
    if isinstance(expr, Op):
        out.append(expr.op)
        for a in expr.args:
            out += ops(a)
    return out


class ParserTests(unittest.TestCase):
    def test_select_list(self):
        v = pv("CREATE VIEW s.v AS SELECT a, t.b, *, t.* FROM t")
        self.assertEqual(v.name.full("dbo"), "s.v")
        self.assertEqual([i.kind for i in v.query.selects[0].items], ["expr", "expr", "star", "qstar"])
        self.assertEqual(v.query.selects[0].items[1].expr.parts, ["t", "b"])
        self.assertEqual(v.query.selects[0].items[3].qualifier, "t")

    def test_aliases_with_and_without_as(self):
        sel = pv("CREATE VIEW v AS SELECT a AS x, b y FROM sales.orders AS o JOIN t2 p ON 1 = 1").query.selects[0]
        self.assertEqual([i.alias for i in sel.items], ["x", "y"])
        self.assertEqual(sel.source.alias, "o")
        self.assertEqual(sel.joins[0].source.alias, "p")

    def test_each_join_type(self):
        sel = pv("CREATE VIEW v AS SELECT a FROM t JOIN a ON 1=1 INNER JOIN b ON 1=1 LEFT OUTER JOIN c ON 1=1 "
                 "RIGHT JOIN d ON 1=1 FULL OUTER JOIN e ON 1=1 CROSS JOIN f").query.selects[0]
        self.assertEqual([j.type for j in sel.joins], ["INNER", "INNER", "LEFT", "RIGHT", "FULL", "CROSS"])
        self.assertIsNone(sel.joins[-1].on)

    def test_subquery_source(self):
        src = pv("CREATE VIEW v AS SELECT x.a FROM (SELECT a FROM t) x").query.selects[0].source
        self.assertIsInstance(src, SubquerySource)
        self.assertEqual(src.alias, "x")
        self.assertIsInstance(src.query.selects[0].source, TableSource)

    def test_cte_list(self):
        q = pv("CREATE VIEW v AS WITH a (x) AS (SELECT 1 FROM t), b AS (SELECT x FROM a) SELECT x FROM b").query
        self.assertEqual([c.name for c in q.ctes], ["a", "b"])
        self.assertEqual(q.ctes[0].columns, ["x"])
        self.assertIsNone(q.ctes[1].columns)

    def test_union_all(self):
        q = pv("CREATE VIEW v AS SELECT a FROM t UNION ALL SELECT b FROM u UNION SELECT c FROM w").query
        self.assertEqual(len(q.selects), 3)
        self.assertEqual(q.ops, ["UNION ALL", "UNION"])

    def test_case_both_forms(self):
        items = pv("CREATE VIEW v AS SELECT CASE WHEN a > 1 THEN 'x' ELSE 'y' END s, "
                   "CASE b WHEN 1 THEN 'one' WHEN 2 THEN 'two' END f FROM t").query.selects[0].items
        searched, simple = items[0].expr, items[1].expr
        self.assertIsInstance(searched, Case)
        self.assertIsNone(searched.operand)
        self.assertIsNotNone(searched.else_)
        self.assertIsInstance(simple.operand, ColRef)
        self.assertEqual(len(simple.whens), 2)

    def test_cast(self):
        e = pv("CREATE VIEW v AS SELECT CAST(a AS DECIMAL(10, 2)) d FROM t").query.selects[0].items[0].expr
        self.assertIsInstance(e, Cast)
        self.assertEqual(e.type, "DECIMAL(10,2)")
        self.assertEqual(e.expr.parts, ["a"])

    def test_in_between_like_is_null(self):
        w = pv("CREATE VIEW v AS SELECT a FROM t WHERE a IN (1, 2) AND b NOT BETWEEN 1 AND 5 "
               "AND c LIKE 'x%' AND d IS NOT NULL AND e IS NULL AND NOT f = 1").query.selects[0].where
        self.assertEqual(sorted(set(ops(w))),
                         sorted({"AND", "IN", "NOT BETWEEN", "LIKE", "IS NOT NULL", "IS NULL", "NOT", "="}))

    def test_function_with_distinct(self):
        e = pv("CREATE VIEW v AS SELECT COUNT(DISTINCT a) n, COUNT(*) m FROM t").query.selects[0].items
        self.assertIsInstance(e[0].expr, Func)
        self.assertTrue(e[0].expr.distinct)
        self.assertTrue(e[1].expr.star)

    def test_over_clause(self):
        e = pv("CREATE VIEW v AS SELECT RANK() OVER (PARTITION BY a ORDER BY b DESC, c) r FROM t"
               ).query.selects[0].items[0].expr
        self.assertEqual(e.name, "rank")
        self.assertEqual([r.parts[0] for r in walk(e)], ["a", "b", "c"])

    def test_error_position(self):
        toks = split_statements(tokenize("CREATE VIEW v AS\nSELECT a\nFROM t WHERE"))[0]
        with self.assertRaises(ParseError) as cm:
            parse_view(toks)
        self.assertEqual(cm.exception.message, "expected expression, found end of file")
        toks = split_statements(tokenize("CREATE VIEW v AS\n  SELECT a,\n  FROM t;"))[0]
        with self.assertRaises(ParseError) as cm:
            parse_view(toks)
        self.assertEqual((cm.exception.token.line, cm.exception.token.col), (3, 3))
        self.assertEqual(cm.exception.message, "expected expression, found 'FROM'")


if __name__ == "__main__":
    unittest.main()
