"""Text and JSON output for lineage, diagnostics, and impact."""
import json

from .graph import object_of


def format_diag(d):
    return f"{d.file}:{d.line}:{d.col}: {d.id} {d.severity} {d.message}"


def summary_line(graph):
    s = graph.stats
    n = s["parse_errors"]
    return (f"Parsed {s['statements']} statements in {s['files']} files: {s['views']} views, "
            f"{s['skipped']} skipped, {n} parse error{'' if n == 1 else 's'}")


def to_dict(graph, views=None):
    views = sorted(graph.views if views is None else views)
    out_views = []
    for name in views:
        r = graph.views[name]
        cols = [{"name": c, "sources": [{"column": n, "kind": k} for n, k in srcs]}
                for c, srcs in sorted(r.columns or [])]
        out_views.append({"name": name, "file": r.file, "line": r.line,
                          "columns": cols, "filters": sorted(r.filters)})
    keep = set(views)
    edges = [{"from": f, "to": t, "kind": k} for f, t, k in graph.edges if object_of(t) in keep]
    diags = [{"file": d.file, "line": d.line, "col": d.col, "id": d.id,
              "severity": d.severity, "message": d.message} for d in graph.diagnostics]
    return {"schema": "vlineage/1", "views": out_views, "edges": edges, "diagnostics": diags}


def to_json(graph, views=None):
    return json.dumps(to_dict(graph, views), indent=2, sort_keys=True) + "\n"


def to_text(graph, views=None):
    lines = []
    for name in sorted(graph.views if views is None else views):
        r = graph.views[name]
        lines.append(f"view {name}  ({r.file}:{r.line})")
        if r.columns is None:
            lines.append("  (output columns unknown)")
        for c, srcs in r.columns or []:
            src = ", ".join(f"{n} [{k}]" for n, k in srcs) or "(no source)"
            lines.append(f"  {c}  <- {src}")
        if r.filters:
            lines.append("  filters: " + ", ".join(sorted(r.filters)))
    lines.append("")
    lines += [format_diag(d) for d in graph.diagnostics]
    lines.append(summary_line(graph))
    return "\n".join(lines) + "\n"


def impact_text(result):
    arrow = "<-" if result["direction"] == "down" else "->"
    lines = [f"Impact of {result['column']} ({result['direction']}):"]
    for c in result["columns"]:
        path = f" {arrow} ".join(c["path"])
        lines.append(f"depth {c['depth']}  {c['column']}  {arrow} {path}  [{c['kind']}]")
    if not result["columns"]:
        lines.append("(no column)")
    if result["filters"]:
        lines.append("filters:")
        lines += [f"  {f['view']}  (via {', '.join(f['via'])})" for f in result["filters"]]
    return "\n".join(lines) + "\n"


def impact_json(result):
    return json.dumps(result, indent=2, sort_keys=True) + "\n"
