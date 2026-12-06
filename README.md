# sql-lineage-extractor

[![ci](https://github.com/andrew-myers-collab/sql-lineage-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/andrew-myers-collab/sql-lineage-extractor/actions/workflows/ci.yml)

## Problem

Before you rename or change a table column, you must know which views and report columns use it. Views that stack on other views hide this. `vlineage` parses SQL view definitions in a documented subset, builds column-level lineage, writes the graph as JSON or Mermaid, and lists every downstream column that a changed column affects. It uses the Python standard library only and never connects to a database.

## Quick start

```
python demo.py                                   # samples -> temp folder, prints findings
python -m vlineage sample-data --out sample_data
python -m vlineage extract sample_data/views --catalog sample_data/catalog.json --format text
python -m vlineage extract sample_data/views --catalog sample_data/catalog.json --format mermaid --view rpt.v_region_sales
python -m vlineage impact sample_data/views --catalog sample_data/catalog.json --column sales.order_lines.unit_price
python -m unittest discover -s tests -t .
```

Commands:

- `extract PATH [PATH ...] [--catalog FILE.json] [--format json|mermaid|text] [--view NAME] [--filters] [--out FILE] [--default-schema NAME]`. PATH is a `.sql` file or a folder (recursive, `*.sql`, sorted). `--view` limits the output to the view and every view it depends on. `--filters` adds filter edges to Mermaid. Exit 0: no ERROR diagnostic; 1: one or more ERROR; 2: usage error or no file found.
- `impact PATH [PATH ...] --column NAME [--catalog FILE] [--direction down|up] [--format text|json] [--default-schema NAME]`. NAME is `schema.table.column` or `table.column`. Exit 0 (the list can be empty); 2: the column is not in the graph.
- `sample-data --out DIR`. Writes the synthetic sample. Exit 0.

## Sample output

`python demo.py` (real output; the temp path is shortened):

```
Parsed 12 statements in 11 files: 10 views, 1 skipped, 1 parse error
LIN001 ERROR bad/v_broken.sql:3:1 expected FROM, found ';'
LIN002 WARN bad/v_broken.sql:4:1 statement is not CREATE VIEW, skipped (UPDATE)
LIN020 ERROR bad/v_ambiguous.sql:3:20 ambiguous column "region" (orders, customers)
LIN024 WARN bad/v_union.sql:3:16 expression has no name; output column is "expr_2"
LIN027 ERROR bad/v_star.sql:3:8 cannot expand "*": columns of "sales.legacy_orders" are unknown
LIN028 ERROR bad/v_union.sql:5:1 UNION branch has 1 column(s), first branch has 2
LIN030 ERROR bad/v_cycle_a.sql:2:13 dependency cycle: sales.v_cycle_a -> sales.v_cycle_b -> sales.v_cycle_a
LIN030 ERROR bad/v_cycle_b.sql:2:13 dependency cycle: sales.v_cycle_b -> sales.v_cycle_a -> sales.v_cycle_b
LIN032 WARN bad/v_star.sql:3:15 source "sales.legacy_orders" is neither a parsed view nor a catalog table

Impact of sales.order_lines.unit_price (down):
  depth 1  sales.v_order_lines.line_amount   [derived]
  depth 2  sales.v_order_totals.total_amount [derived]
  depth 3  rpt.v_region_sales.sales_band     [derived]
  depth 3  rpt.v_region_sales.total_amount   [derived]

Impact of sales.orders.status (down):
  (no column)
  filter  rpt.v_all_contacts  (via sales.orders.status)
  filter  sales.v_ambiguous  (via sales.orders.status)
  filter  sales.v_order_lines  (via sales.orders.status)

Mermaid for rpt.v_region_sales written to <temp>/region_sales.mmd (16 nodes, 11 edges)
```

`impact` text output shows one path per column:

```
depth 2  sales.v_order_totals.total_amount  <- sales.v_order_lines.line_amount <- sales.order_lines.unit_price  [derived]
```

Mermaid for `rpt.v_region_sales` (solid arrow = direct, dotted arrow = derived):

```mermaid
flowchart LR
  subgraph s1["ref.regions"]
    n1["region_name"]
  end
  subgraph s2["rpt.v_region_sales"]
    n2["order_count"]
    n3["region_name"]
    n4["sales_band"]
    n5["total_amount"]
  end
  subgraph s3["sales.order_lines"]
    n6["qty"]
    n7["unit_price"]
  end
  subgraph s4["sales.orders"]
    n8["order_id"]
    n9["region"]
  end
  subgraph s5["sales.v_order_lines"]
    n10["line_amount"]
    n11["order_id"]
    n12["region"]
  end
  subgraph s6["sales.v_order_totals"]
    n13["line_count"]
    n14["order_id"]
    n15["region"]
    n16["total_amount"]
  end
  n1 --> n3
  n6 -.-> n10
  n7 -.-> n10
  n8 --> n11
  n9 --> n12
  n10 -.-> n16
  n11 --> n14
  n12 --> n15
  n14 -.-> n2
  n16 -.-> n4
  n16 -.-> n5
```

## Supported SQL

Keywords are case-insensitive. Unquoted identifiers fold to lower case; `"x"` and `[x]` keep case and can hold spaces. A missing schema gets `--default-schema` (default `dbo`). Statements end at `;` or end of file; a file can hold several. `--` and `/* */` comments are skipped.

```
view    := CREATE [OR REPLACE] VIEW name ['(' ident {',' ident} ')'] AS query
query   := [WITH cte {',' cte}] select {(UNION [ALL]) select}
cte     := ident ['(' ident {',' ident} ')'] AS '(' query ')'
select  := SELECT [DISTINCT] item {',' item} FROM source {join}
           [WHERE expr] [GROUP BY expr {',' expr}] [HAVING expr] [ORDER BY expr [ASC|DESC] {...}]
item    := '*' | ident '.' '*' | expr [[AS] ident]
source  := name [[AS] ident] | '(' query ')' [AS] ident
join    := [INNER | LEFT [OUTER] | RIGHT [OUTER] | FULL [OUTER] | CROSS] JOIN source [ON expr]
expr    := usual precedence: OR < AND < NOT < comparison (incl. IS [NOT] NULL, [NOT] IN (list),
           [NOT] BETWEEN, [NOT] LIKE) < + - || < * / % < unary - < primary
primary := literal | colref | func '(' [DISTINCT] [expr {',' expr} | '*'] ')' [OVER '(' ... ')']
           | CASE [expr] WHEN expr THEN expr {...} [ELSE expr] END | CAST '(' expr AS type ')' | '(' expr ')'
```

`OVER (...)` accepts `PARTITION BY` and `ORDER BY` lists. The grammar forms come from ISO/IEC 9075-2:2023 (SQL/Foundation); the subset is a small part of it.

The optional catalog lists base tables:

```json
{"tables": {"sales.orders": ["order_id", "customer_id", "order_date", "amount", "region"]}}
```

## Edge kinds

| Kind | Meaning | Example |
|---|---|---|
| `direct` | The output column is a bare column reference, optionally inside `CAST`. | `SELECT o.region` gives `sales.orders.region -> sales.v_order_lines.region` |
| `derived` | The column is somewhere else in the expression (function, `CASE`, arithmetic, `OVER`). | `l.qty * l.unit_price AS line_amount` gives `sales.order_lines.unit_price -> sales.v_order_lines.line_amount` |
| `filter` | The column is in `WHERE`, `JOIN ON`, `GROUP BY` or `HAVING` of any select of the view (CTEs included). The target is `schema.view.*`. `ORDER BY` is ignored. | `WHERE o.status <> 'X'` gives `sales.orders.status -> sales.v_order_lines.*` |

Lineage passes through CTEs and subqueries to the base columns. A column stays `direct` only if every step is direct.

## Diagnostics

Text form: `views/sales_summary.sql:14:9: LIN020 ERROR ambiguous column "region" (orders, customers)`.

| ID | Severity | Meaning |
|---|---|---|
| LIN001 | ERROR | Parse error (expected token, found token) or unknown character. The view is skipped; other statements continue. |
| LIN002 | WARN | A statement that is not `CREATE VIEW` is skipped. |
| LIN020 | ERROR | Unqualified column is in more than one source. No binding is made. |
| LIN021 | ERROR | Unknown qualifier. |
| LIN022 | ERROR | Unknown column; every source in scope is known. |
| LIN023 | WARN | Column not found and a source has no catalog entry; bound to `?.column`. |
| LIN024 | WARN | Expression has no name; the output column is `expr_N`. |
| LIN025 | ERROR | View (or CTE) column list has the wrong length. |
| LIN026 | ERROR | Duplicate output column name. |
| LIN027 | ERROR | `*` or `t.*` over a source with unknown columns; the view output is unknown. |
| LIN028 | ERROR | `UNION` branches have different widths. |
| LIN030 | ERROR | Dependency cycle among views (one finding per view in the cycle). Edges are kept. |
| LIN031 | ERROR | Duplicate view name across files; the first file (sorted path) wins. |
| LIN032 | WARN | With `--catalog`: a source is neither a parsed view nor a catalog table. |

## Impact walk

`impact --direction down` does a breadth-first walk from the column along `direct` and `derived` edges. Each reached column is listed once, with its shortest depth and one path (the first found, with sources in sorted order). The path kind is `derived` if any step is derived. Views that the column reaches only through a `filter` edge are listed in a separate `filters` block. `--direction up` does the same walk on reversed edges; its `filters` block lists the filter columns of each view on the walk. The walk stops at a node it has already visited, so cycles end.

## Design notes

- Hand-written lexer (`lexer.py`) and recursive descent parser (`parser.py`) to an AST of dataclasses. No regex parsing of whole statements and no third-party package.
- `resolve.py` builds a scope per select, binds each column, and expands `*`. A view used as a source is resolved first, so lineage is transitive. Inside a dependency cycle, the output names come from the select list alone.
- `graph.py` collects edges and diagnostics and does the impact walk. `mermaid.py` and `report.py` write output. All lists are sorted, so output is deterministic.
- The catalog is optional. Without it, a single-source reference binds to that source, and an unresolved column in a multi-source select gets LIN023, never a guess.

## Limits

- Not supported: `INSERT`, `UPDATE`, `MERGE`, `SELECT INTO`, `CREATE TABLE AS`, stored procedures and functions, recursive CTEs, scalar subqueries in the select list, subqueries in `IN`, `APPLY`, `LATERAL`, `PIVOT`, row limits (`TOP`, `LIMIT`, `OFFSET`, `FETCH`), and window frame clauses (`ROWS`, `RANGE`).
- No database connection and no catalog import from a database. No DOT or HTML output, no comparison of two graphs, no SQL formatting.
- This is a subset, not a full SQL parser, and it does not follow any vendor dialect. Vendor syntax that falls outside the grammar gives LIN001.
- Node keys split at the last `.`; a quoted name that holds a `.` gives a wrong object name in Mermaid groups.
- In JSON output, the columns of a view are sorted by name, not by select order.

All data is synthetic. "Acme Demo Retail" and every table, column, and value in `sample_data/` are invented.
