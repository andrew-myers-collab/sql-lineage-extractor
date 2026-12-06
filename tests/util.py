"""Shared helpers for the tests."""
import contextlib
import io

from vlineage import cli
from vlineage.graph import build, normalize_catalog
from vlineage.lexer import split_statements, tokenize
from vlineage.parser import parse_view
from vlineage.sampledata import CATALOG

CAT = CATALOG["tables"]


def run(sql, catalog=None, schema="dbo", file="t.sql"):
    """Build a graph from one SQL text. catalog is a {"schema.table": [cols]} dict."""
    cat = normalize_catalog({"tables": catalog}, schema) if catalog is not None else None
    return build([(file, sql)], cat, schema)


def run_many(files, catalog=None, schema="dbo"):
    cat = normalize_catalog({"tables": catalog}, schema) if catalog is not None else None
    return build(files, cat, schema)


def ids(graph):
    return [d.id for d in graph.diagnostics]


def cols(graph, view):
    return dict(graph.views[view].columns)


def pv(sql):
    return parse_view(split_statements(tokenize(sql))[0])


def call(argv):
    """Run the CLI. Return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()
