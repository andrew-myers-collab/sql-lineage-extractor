import unittest

from tests.util import ids, run
from vlineage.lexer import split_statements, tokenize
from vlineage.parser import fold


def kinds(src):
    return [(t.kind, t.value) for t in tokenize(src)[:-1]]


class LexerTests(unittest.TestCase):
    def test_comments_skipped(self):
        self.assertEqual(kinds("a -- line\n/* block\n more */ b"), [("ident", "a"), ("ident", "b")])

    def test_quoted_identifiers_keep_case(self):
        toks = tokenize('"Order Date" [Ship To] Region')
        self.assertEqual([(t.kind, t.value) for t in toks[:3]],
                         [("qident", "Order Date"), ("qident", "Ship To"), ("ident", "Region")])
        self.assertEqual([fold(t) for t in toks[:3]], ["Order Date", "Ship To", "region"])

    def test_doubled_quote_in_string(self):
        t = tokenize("'it''s'")[0]
        self.assertEqual((t.kind, t.value), ("string", "it's"))

    def test_numbers(self):
        self.assertEqual([t.value for t in tokenize("42 3.14 .5 1e3")[:-1]], ["42", "3.14", ".5", "1e3"])
        self.assertTrue(all(t.kind == "number" for t in tokenize("42 3.14 .5 1e3")[:-1]))

    def test_line_and_column(self):
        toks = tokenize("SELECT a,\n  bb <> c")
        self.assertEqual([(t.text, t.line, t.col) for t in toks[:-1]],
                         [("SELECT", 1, 1), ("a", 1, 8), (",", 1, 9), ("bb", 2, 3), ("<>", 2, 6), ("c", 2, 9)])

    def test_multi_statement_split(self):
        stmts = split_statements(tokenize("SELECT 1; ; SELECT 2;\nSELECT 3"))
        self.assertEqual(len(stmts), 3)
        self.assertEqual(stmts[0][-1].value, ";")
        self.assertEqual(stmts[2][-1].kind, "eof")

    def test_unknown_character_gives_lin001(self):
        g = run("CREATE VIEW v AS\nSELECT a @ b FROM t;")
        self.assertEqual(ids(g), ["LIN001"])
        d = g.diagnostics[0]
        self.assertEqual((d.line, d.col), (2, 10))
        self.assertIn("unknown character '@'", d.message)


if __name__ == "__main__":
    unittest.main()
