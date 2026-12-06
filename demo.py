"""Write the synthetic samples to a temp folder, extract lineage, and print the findings."""
import sys
import tempfile
from pathlib import Path

from vlineage import graph as g
from vlineage import mermaid, report, sampledata


def main():
    tmp = Path(tempfile.mkdtemp(prefix="vlineage-demo-"))
    sampledata.write(tmp)
    graph = g.load([tmp / "views"], tmp / "catalog.json")
    print(report.summary_line(graph))
    for d in sorted(graph.diagnostics, key=lambda d: (d.id, d.file, d.line, d.col)):
        print(f"{d.id} {d.severity} {d.file}:{d.line}:{d.col} {d.message}")

    for col in ("sales.order_lines.unit_price", "sales.orders.status"):
        result = g.impact(graph, col, "down")
        print(f"\nImpact of {col} (down):")
        width = max((len(c["column"]) for c in result["columns"]), default=0)
        for c in result["columns"]:
            print(f"  depth {c['depth']}  {c['column']:<{width}} [{c['kind']}]")
        if not result["columns"]:
            print("  (no column)")
        for f in result["filters"]:
            print(f"  filter  {f['view']}  (via {', '.join(f['via'])})")

    view = "rpt.v_region_sales"
    text, n_nodes, n_edges = mermaid.render(graph, g.upstream_closure(graph, view))
    out = tmp / "region_sales.mmd"
    out.write_text(text, encoding="utf-8")
    print(f"\nMermaid for {view} written to {out} ({n_nodes} nodes, {n_edges} edges)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
