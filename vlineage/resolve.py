"""Bind column references to sources and compute column-level lineage per view."""
from dataclasses import dataclass, field
from typing import Optional

from .parser import (ColRef, SubquerySource, TableSource, is_direct, walk)


@dataclass
class Diag:
    file: str
    line: int
    col: int
    id: str
    severity: str
    message: str

    def key(self):
        return (self.file, self.line, self.col, self.id, self.message)


@dataclass
class ViewResult:
    name: str
    file: str
    line: int
    columns: Optional[list]  # [(name, [(node, kind)])]; None when the output is unknown
    filters: set = field(default_factory=set)
    deps: set = field(default_factory=set)


@dataclass
class Src:
    """One FROM source in a select scope."""
    names: set             # qualifiers that match this source
    label: str             # short name for messages
    kind: str              # 'table', 'view', 'derived' (CTE or subquery)
    full: Optional[str]    # schema.name for tables and views
    cols: Optional[dict]   # column -> [(node, kind)]; None when unknown


def merge(sources):
    """Remove duplicate nodes; 'derived' wins over 'direct'. Return a sorted list."""
    best = {}
    for node, kind in sources:
        if best.get(node) != "derived":
            best[node] = kind
    return sorted(best.items())


class _Ctx:
    def __init__(self, view, file):
        self.view, self.file = view, file
        self.filters, self.deps = set(), set()


class Resolver:
    def __init__(self, views, catalog, catalog_given, default_schema, diags):
        self.views = views            # full name -> (View AST, file)
        self.catalog = catalog        # full name -> [columns]
        self.catalog_given = catalog_given
        self.schema = default_schema
        self.diags = diags
        self.results = {}
        self.stack = []

    def diag(self, line, col, did, sev, msg):
        self.diags.append(Diag(self.stack[-1].file, line, col, did, sev, msg))

    # views
    def resolve_all(self):
        for name in sorted(self.views):
            self.resolve_view(name)
        return self.results

    def resolve_view(self, name):
        if name in self.results:
            return self.results[name]
        view, file = self.views[name]
        ctx = _Ctx(view, file)
        self.stack.append(ctx)
        try:
            cols = self.query(view.query, {}, need_names=view.columns is None)
            if cols is not None and view.columns is not None:
                if len(view.columns) != len(cols):
                    self.diag(view.name.line, view.name.col, "LIN025", "ERROR",
                              f"view column list has {len(view.columns)} names, query has {len(cols)} columns")
                else:
                    cols = [(n, s) for n, (_, s) in zip(view.columns, cols)]
            if cols is not None:
                seen = set()
                for n, _ in cols:
                    if n in seen:
                        self.diag(view.name.line, view.name.col, "LIN026", "ERROR",
                                  f'duplicate output column "{n}"')
                    seen.add(n)
            res = ViewResult(name, file, view.line, cols, ctx.filters, ctx.deps)
        finally:
            self.stack.pop()
        self.results[name] = res
        return res

    def view_names(self, name):
        """Output column names of a parsed view, or None when unknown."""
        if any(c.view is self.views[name][0] for c in self.stack):
            return self.shallow_names(self.views[name][0])  # dependency cycle
        res = self.resolve_view(name)
        return None if res.columns is None else [n for n, _ in res.columns]

    @staticmethod
    def shallow_names(view):
        # Output names from the AST alone; used inside a dependency cycle.
        if view.columns is not None:
            return list(view.columns)
        names = []
        for i, item in enumerate(view.query.selects[0].items, 1):
            if item.kind != "expr":
                return None
            names.append(item.alias or (item.expr.parts[-1] if isinstance(item.expr, ColRef) else f"expr_{i}"))
        return names

    # queries
    def query(self, q, ctes, need_names):
        env = dict(ctes)
        for cte in q.ctes:
            cols = self.query(cte.query, env, need_names=cte.columns is None)
            if cols is not None and cte.columns is not None:
                if len(cte.columns) != len(cols):
                    self.diag(cte.line, cte.col, "LIN025", "ERROR",
                              f'CTE "{cte.name}" column list has {len(cte.columns)} names, query has {len(cols)} columns')
                else:
                    cols = [(n, s) for n, (_, s) in zip(cte.columns, cols)]
            env[cte.name] = None if cols is None else dict(cols)
        branches = [self.select(s, env, need_names and i == 0) for i, s in enumerate(q.selects)]
        known = [(s, b) for s, b in zip(q.selects, branches) if b is not None]
        if known:
            width = len(known[0][1])
            for s, b in known[1:]:
                if len(b) != width:
                    self.diag(s.line, s.col, "LIN028", "ERROR",
                              f"UNION branch has {len(b)} column(s), first branch has {width}")
        if any(b is None for b in branches):
            return None
        out = []
        for i, (name, srcs) in enumerate(branches[0]):
            allsrc = list(srcs)
            for b in branches[1:]:
                if i < len(b):
                    allsrc += b[i][1]
            out.append((name, merge(allsrc)))
        return out

    def make_src(self, source, ctes):
        if isinstance(source, SubquerySource):
            cols = self.query(source.query, ctes, need_names=True)
            return Src({source.alias}, source.alias, "derived", None, None if cols is None else dict(cols))
        n = source.name
        names = {source.alias} if source.alias else {n.name, n.full(self.schema)}
        if n.schema is None and n.name in ctes:
            return Src(names, source.alias or n.name, "derived", None, ctes[n.name])
        full = n.full(self.schema)
        if full in self.views:
            self.stack[-1].deps.add(full)
            vn = self.view_names(full)
            cols = None if vn is None else {c: [(f"{full}.{c}", "direct")] for c in vn}
            return Src(names, n.name, "view", full, cols)
        if full in self.catalog:
            return Src(names, n.name, "table", full, {c: [(f"{full}.{c}", "direct")] for c in self.catalog[full]})
        if self.catalog_given:
            self.diag(n.line, n.col, "LIN032", "WARN",
                      f'source "{full}" is neither a parsed view nor a catalog table')
        return Src(names, n.name, "table", full, None)

    def select(self, sel, ctes, need_names):
        scope = [self.make_src(sel.source, ctes)] + [self.make_src(j.source, ctes) for j in sel.joins]
        ctx = self.stack[-1]
        for e in [j.on for j in sel.joins] + [sel.where, sel.having] + sel.group_by:
            for ref in walk(e):
                ctx.filters.update(node for node, _ in self.ref(ref, scope))
        out, unknown = [], False
        for i, item in enumerate(sel.items, 1):
            if item.kind in ("star", "qstar"):
                targets = scope
                if item.kind == "qstar":
                    targets = [s for s in scope if item.qualifier in s.names]
                    if not targets:
                        self.diag(item.line, item.col, "LIN021", "ERROR", f'unknown qualifier "{item.qualifier}"')
                        unknown = True
                for s in targets:
                    if s.cols is None:
                        self.diag(item.line, item.col, "LIN027", "ERROR",
                                  f'cannot expand "*": columns of "{s.full or s.label}" are unknown')
                        unknown = True
                    else:
                        out += [(c, list(v)) for c, v in s.cols.items()]
                continue
            srcs = [x for ref in walk(item.expr) for x in self.ref(ref, scope)]
            if not is_direct(item.expr):
                srcs = [(node, "derived") for node, _ in srcs]
            name = item.alias
            if name is None and isinstance(item.expr, ColRef):
                name = item.expr.parts[-1]
            if name is None:
                name = f"expr_{i}"
                if need_names:
                    self.diag(item.line, item.col, "LIN024", "WARN",
                              f'expression has no name; output column is "{name}"')
            out.append((name, merge(srcs)))
        return None if unknown else out

    def ref(self, ref, scope):
        """Return [(node, kind)] for one column reference, or [] with a diagnostic."""
        c = ref.parts[-1]
        if len(ref.parts) > 1:
            q = ".".join(ref.parts[:-1])
            matches = [s for s in scope if q in s.names]
            if not matches:
                self.diag(ref.line, ref.col, "LIN021", "ERROR", f'unknown qualifier "{q}"')
                return []
            return self.bind(ref, matches[0], c)
        if len(scope) == 1:
            return self.bind(ref, scope[0], c)
        has = [s for s in scope if s.cols is not None and c in s.cols]
        if len(has) == 1:
            return list(has[0].cols[c])
        if len(has) > 1:
            self.diag(ref.line, ref.col, "LIN020", "ERROR",
                      f'ambiguous column "{c}" ({", ".join(s.label for s in has)})')
            return []
        if all(s.cols is not None for s in scope):
            self.diag(ref.line, ref.col, "LIN022", "ERROR", f'unknown column "{c}"')
            return []
        self.diag(ref.line, ref.col, "LIN023", "WARN",
                  f'column "{c}" not resolved: a source has no catalog entry')
        return [(f"?.{c}", "direct")]

    def bind(self, ref, s, c):
        if s.cols is None:
            if s.full:
                return [(f"{s.full}.{c}", "direct")]
            self.diag(ref.line, ref.col, "LIN023", "WARN",
                      f'column "{c}" not resolved: columns of "{s.label}" are unknown')
            return [(f"?.{c}", "direct")]
        if c in s.cols:
            return list(s.cols[c])
        self.diag(ref.line, ref.col, "LIN022", "ERROR", f'unknown column "{c}" in "{s.label}"')
        return []
