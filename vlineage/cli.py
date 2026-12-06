"""Command line: vlineage extract | impact | sample-data."""
import argparse
import sys

from . import graph as g
from . import mermaid, report, sampledata


def build_parser():
    ap = argparse.ArgumentParser(prog="vlineage", description="Column-level lineage for SQL views.")
    sub = ap.add_subparsers(dest="command", required=True)

    ex = sub.add_parser("extract", help="parse views and write the lineage graph")
    ex.add_argument("paths", nargs="+", metavar="PATH")
    ex.add_argument("--catalog")
    ex.add_argument("--format", choices=["json", "mermaid", "text"], default="json")
    ex.add_argument("--view")
    ex.add_argument("--filters", action="store_true")
    ex.add_argument("--out")
    ex.add_argument("--default-schema", default="dbo")

    im = sub.add_parser("impact", help="list columns affected by a column change")
    im.add_argument("paths", nargs="+", metavar="PATH")
    im.add_argument("--column", required=True)
    im.add_argument("--catalog")
    im.add_argument("--direction", choices=["down", "up"], default="down")
    im.add_argument("--format", choices=["text", "json"], default="text")
    im.add_argument("--default-schema", default="dbo")

    sd = sub.add_parser("sample-data", help="write the synthetic sample")
    sd.add_argument("--out", required=True)
    return ap


def object_key(name, default_schema):
    """Add the default schema to a one-part object name."""
    return name if "." in name else f"{default_schema}.{name}"


def column_key(name, nodes, default_schema):
    """Find a graph node for 'schema.table.column' or 'table.column'."""
    if name.count(".") == 1:
        name = f"{default_schema}.{name}"
    for cand in (name, name.lower()):
        if cand in nodes:
            return cand
    return None


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "sample-data":
        sampledata.write(args.out)
        print(f"wrote sample data to {args.out}")
        return 0
    try:
        graph = g.load(args.paths, args.catalog, args.default_schema)
    except (g.UsageError, OSError, ValueError) as e:
        print(f"vlineage: error: {e}", file=sys.stderr)
        return 2

    if args.command == "impact":
        node = column_key(args.column, graph.nodes, args.default_schema)
        if node is None:
            print(f'vlineage: error: column "{args.column}" is not in the graph', file=sys.stderr)
            return 2
        result = g.impact(graph, node, args.direction)
        sys.stdout.write(report.impact_json(result) if args.format == "json" else report.impact_text(result))
        return 0

    views = None
    if args.view:
        name = object_key(args.view, args.default_schema)
        name = name if name in graph.views else name.lower()
        if name not in graph.views:
            print(f'vlineage: error: view "{args.view}" is not in the graph', file=sys.stderr)
            return 2
        views = g.upstream_closure(graph, name)
    if args.format == "json":
        text = report.to_json(graph, views)
    elif args.format == "mermaid":
        text = mermaid.render(graph, views, args.filters)[0]
    else:
        text = report.to_text(graph, views)
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    if args.format != "text":
        for d in graph.diagnostics:
            print(report.format_diag(d), file=sys.stderr)
    return 1 if graph.has_error() else 0
