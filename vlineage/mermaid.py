"""Write the lineage graph as a Mermaid flowchart (deterministic)."""
from .graph import object_of

ARROWS = {"direct": "-->", "derived": "-.->", "filter": "-. filter .->"}


def label(text):
    return '"' + text.replace('"', "#quot;") + '"'


def render(graph, views=None, filters=False):
    """Return (text, node count, edge count). views limits the output to these views."""
    views = set(graph.views) if views is None else set(views)
    edges = [e for e in graph.edges
             if object_of(e[1]) in views and (filters or e[2] != "filter")]
    nodes = {n for e in edges for n in e[:2]}
    for v in views:
        nodes.update(f"{v}.{c}" for c, _ in graph.views[v].columns or [])
    ids = {n: f"n{i}" for i, n in enumerate(sorted(nodes), 1)}
    groups = {}
    for n in sorted(nodes):
        groups.setdefault(object_of(n), []).append(n)
    lines = ["flowchart LR"]
    for i, obj in enumerate(sorted(groups), 1):
        lines.append(f"  subgraph s{i}[{label(obj)}]")
        lines += [f"    {ids[n]}[{label(n.rsplit('.', 1)[1])}]" for n in groups[obj]]
        lines.append("  end")
    lines += [f"  {ids[f]} {ARROWS[k]} {ids[t]}" for f, t, k in edges]
    return "\n".join(lines) + "\n", len(nodes), len(edges)
