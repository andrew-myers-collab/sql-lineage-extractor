"""Load SQL files, resolve all views, build the lineage graph, and walk impact."""
import json
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

from .lexer import split_statements, tokenize
from .parser import ParseError, is_view_statement, parse_view
from .resolve import Diag, Resolver


class UsageError(Exception):
    pass


@dataclass
class Graph:
    views: dict                  # full name -> ViewResult
    edges: list                  # sorted [(from, to, kind)]
    diagnostics: list            # sorted [Diag]
    nodes: set
    stats: dict = field(default_factory=dict)
    default_schema: str = "dbo"

    def has_error(self):
        return any(d.severity == "ERROR" for d in self.diagnostics)


def object_of(node):
    """'sales.orders.amount' -> 'sales.orders'."""
    return node.rsplit(".", 1)[0]


def collect_files(paths):
    """Return sorted [(display path, Path)] for files and folders (recursive *.sql)."""
    found = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            found += [(f.relative_to(path).as_posix(), f) for f in path.rglob("*.sql") if f.is_file()]
        elif path.is_file():
            found.append((path.as_posix(), path))
    found.sort(key=lambda x: x[1].as_posix())
    if not found:
        raise UsageError("no .sql file found in: " + " ".join(map(str, paths)))
    return found


def load_catalog(path, default_schema="dbo"):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return normalize_catalog(data, default_schema)


def normalize_catalog(data, default_schema="dbo"):
    out = {}
    for name, cols in (data or {}).get("tables", {}).items():
        name = name.lower()
        if "." not in name:
            name = f"{default_schema}.{name}"
        out[name] = [c.lower() for c in cols]
    return out


def load(paths, catalog_path=None, default_schema="dbo"):
    files = collect_files(paths)
    sources = [(disp, f.read_text(encoding="utf-8")) for disp, f in files]
    catalog = load_catalog(catalog_path, default_schema) if catalog_path else None
    return build(sources, catalog, default_schema)


def build(sources, catalog=None, default_schema="dbo"):
    """sources: [(display path, SQL text)]; catalog: normalized dict or None."""
    diags, parsed = [], {}
    stats = {"files": len(sources), "statements": 0, "views": 0, "skipped": 0, "parse_errors": 0}
    for disp, text in sources:
        for stmt in split_statements(tokenize(text)):
            stats["statements"] += 1
            first = stmt[0]
            if not is_view_statement(stmt):
                stats["skipped"] += 1
                diags.append(Diag(disp, first.line, first.col, "LIN002", "WARN",
                                  f"statement is not CREATE VIEW, skipped ({first.text.upper()})"))
                continue
            bad = next((t for t in stmt if t.kind == "error"), None)
            if bad:
                stats["parse_errors"] += 1
                diags.append(Diag(disp, bad.line, bad.col, "LIN001", "ERROR", bad.value))
                continue
            try:
                view = parse_view(stmt)
            except ParseError as e:
                stats["parse_errors"] += 1
                diags.append(Diag(disp, e.token.line, e.token.col, "LIN001", "ERROR", e.message))
                continue
            full = view.name.full(default_schema)
            if full in parsed:
                diags.append(Diag(disp, view.name.line, view.name.col, "LIN031", "ERROR",
                                  f'duplicate view "{full}" (first defined in {parsed[full][1]})'))
                continue
            parsed[full] = (view, disp)
            stats["views"] += 1

    results = Resolver(parsed, catalog or {}, catalog is not None, default_schema, diags).resolve_all()

    # Dependency cycles among views.
    for name in sorted(results):
        path = _cycle_path({n: r.deps for n, r in results.items()}, name)
        if path:
            v = parsed[name][0]
            diags.append(Diag(results[name].file, v.name.line, v.name.col, "LIN030", "ERROR",
                              "dependency cycle: " + " -> ".join(path)))

    edges, nodes = set(), set()
    for name, r in results.items():
        for col, srcs in r.columns or []:
            nodes.add(f"{name}.{col}")
            for node, kind in srcs:
                edges.add((node, f"{name}.{col}", kind))
        for node in r.filters:
            edges.add((node, f"{name}.*", "filter"))
    for f, t, k in edges:
        nodes.add(f)
        if k != "filter":
            nodes.add(t)
    for table, cols in (catalog or {}).items():
        nodes.update(f"{table}.{c}" for c in cols)

    uniq = {d.key(): d for d in diags}
    diags = sorted(uniq.values(), key=lambda d: d.key())
    return Graph(results, sorted(edges), diags, nodes, stats, default_schema)


def _cycle_path(deps, start):
    """Return [start, ..., start] when start reaches itself, else None."""
    parent, queue, seen = {}, deque([start]), {start}
    while queue:
        u = queue.popleft()
        for v in sorted(deps.get(u, ())):
            if v == start:
                path = [u]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                return path[::-1] + [start]
            if v not in seen:
                seen.add(v)
                parent[v] = u
                queue.append(v)
    return None


def upstream_closure(graph, view):
    """The view and every view it depends on, directly or through other views."""
    keep, queue = {view}, deque([view])
    while queue:
        for d in sorted(graph.views[queue.popleft()].deps):
            if d in graph.views and d not in keep:
                keep.add(d)
                queue.append(d)
    return keep


def impact(graph, node, direction="down"):
    """Breadth-first walk along direct and derived edges. Return a dict."""
    down = direction == "down"
    adj = defaultdict(list)
    for f, t, k in graph.edges:
        if k != "filter":
            if down:
                adj[f].append((t, k))
            else:
                adj[t].append((f, k))
    depth, parent, derived = {node: 0}, {}, {node: False}
    queue = deque([node])
    while queue:
        u = queue.popleft()
        for v, k in sorted(adj[u]):
            if v not in depth:  # visited nodes stop the walk (cycles)
                depth[v], parent[v] = depth[u] + 1, u
                derived[v] = derived[u] or k == "derived"
                queue.append(v)
    reached = sorted((n for n in depth if n != node), key=lambda n: (depth[n], n))
    columns = []
    for n in reached:
        path, u = [], n
        while u != node:
            u = parent[u]
            path.append(u)
        columns.append({"column": n, "depth": depth[n], "path": path,
                        "kind": "derived" if derived[n] else "direct"})

    block = defaultdict(set)
    filt = [(f, t) for f, t, k in graph.edges if k == "filter"]
    if down:
        hit_views = {object_of(n) for n in reached}
        for f, t in filt:
            if f in depth and object_of(t) not in hit_views:
                block[object_of(t)].add(f)
    else:
        views = {object_of(n) for n in depth if object_of(n) in graph.views}
        for f, t in filt:
            if object_of(t) in views and f not in depth:
                block[object_of(t)].add(f)
    filters = [{"view": v, "via": sorted(block[v])} for v in sorted(block)]
    return {"column": node, "direction": direction, "columns": columns, "filters": filters}
