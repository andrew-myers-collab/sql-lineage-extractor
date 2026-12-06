"""Recursive descent parser for CREATE VIEW statements in the documented subset."""
from dataclasses import dataclass, field
from typing import Optional


class ParseError(Exception):
    def __init__(self, message, token):
        super().__init__(message)
        self.message = message
        self.token = token


# ---- AST ----------------------------------------------------------------

@dataclass
class Name:
    schema: Optional[str]
    name: str
    line: int = 0
    col: int = 0

    def full(self, default_schema):
        return f"{self.schema or default_schema}.{self.name}"


@dataclass
class Literal:
    value: str


@dataclass
class ColRef:
    parts: list  # [col] or [qualifier..., col]
    line: int = 0
    col: int = 0


@dataclass
class Op:
    op: str      # '+', '=', 'AND', 'NOT', 'NEG', 'IN', 'BETWEEN', 'LIKE', 'IS NULL', ...
    args: list
    line: int = 0
    col: int = 0


@dataclass
class Func:
    name: str
    args: list
    distinct: bool = False
    star: bool = False
    over: Optional[list] = None  # PARTITION BY and ORDER BY expressions


@dataclass
class Case:
    operand: Optional[object]
    whens: list  # [(when, then)]
    else_: Optional[object] = None


@dataclass
class Cast:
    expr: object
    type: str


@dataclass
class SelectItem:
    kind: str                  # 'star', 'qstar', 'expr'
    expr: Optional[object] = None
    alias: Optional[str] = None
    qualifier: Optional[str] = None
    line: int = 0
    col: int = 0


@dataclass
class TableSource:
    name: Name
    alias: Optional[str] = None


@dataclass
class SubquerySource:
    query: "Query"
    alias: str
    line: int = 0
    col: int = 0


@dataclass
class Join:
    type: str  # INNER, LEFT, RIGHT, FULL, CROSS
    source: object
    on: Optional[object] = None


@dataclass
class Select:
    items: list
    source: object
    joins: list = field(default_factory=list)
    where: Optional[object] = None
    group_by: list = field(default_factory=list)
    having: Optional[object] = None
    order_by: list = field(default_factory=list)
    distinct: bool = False
    line: int = 0
    col: int = 0


@dataclass
class CTE:
    name: str
    columns: Optional[list]
    query: "Query"
    line: int = 0
    col: int = 0


@dataclass
class Query:
    ctes: list
    selects: list
    ops: list = field(default_factory=list)  # 'UNION' or 'UNION ALL' between selects


@dataclass
class View:
    name: Name
    columns: Optional[list]
    query: Query
    line: int = 0
    col: int = 0


def is_view_statement(tokens):
    """True when the statement starts with CREATE [OR REPLACE] VIEW."""
    vals = [t.value if t.kind == "kw" else None for t in tokens[:4]]
    return vals[:2] == ["CREATE", "VIEW"] or vals[:4] == ["CREATE", "OR", "REPLACE", "VIEW"]


def fold(tok):
    """Unquoted identifiers fold to lower case; quoted ones keep case."""
    return tok.value if tok.kind == "qident" else tok.value.lower()


def walk(expr):
    """Yield every ColRef inside an expression."""
    if expr is None or isinstance(expr, Literal):
        return
    if isinstance(expr, ColRef):
        yield expr
    elif isinstance(expr, Op):
        for a in expr.args:
            yield from walk(a)
    elif isinstance(expr, Func):
        for a in expr.args + (expr.over or []):
            yield from walk(a)
    elif isinstance(expr, Case):
        yield from walk(expr.operand)
        for w, t in expr.whens:
            yield from walk(w)
            yield from walk(t)
        yield from walk(expr.else_)
    elif isinstance(expr, Cast):
        yield from walk(expr.expr)


def is_direct(expr):
    """A bare column reference, optionally inside CAST, is a direct use."""
    if isinstance(expr, Cast):
        return is_direct(expr.expr)
    return isinstance(expr, ColRef)


# ---- parser -------------------------------------------------------------

JOIN_START = {"JOIN", "INNER", "LEFT", "RIGHT", "FULL", "CROSS"}
COMPARE = {"=", "<>", "!=", "<", ">", "<=", ">="}


class Parser:
    def __init__(self, tokens):
        self.toks = tokens
        self.pos = 0

    # token helpers
    def peek(self, k=0):
        return self.toks[min(self.pos + k, len(self.toks) - 1)]

    def advance(self):
        t = self.peek()
        if self.pos < len(self.toks) - 1:
            self.pos += 1
        return t

    def is_kw(self, word, k=0):
        t = self.peek(k)
        return t.kind == "kw" and t.value == word

    def is_op(self, op, k=0):
        t = self.peek(k)
        return t.kind == "op" and t.value == op

    def is_ident(self, k=0):
        return self.peek(k).kind in ("ident", "qident")

    def accept_kw(self, word):
        if self.is_kw(word):
            return self.advance()
        return None

    def accept_op(self, op):
        if self.is_op(op):
            return self.advance()
        return None

    def fail(self, expected):
        raise ParseError(f"expected {expected}, found {self.peek().show()}", self.peek())

    def expect_kw(self, word):
        return self.accept_kw(word) or self.fail(word)

    def expect_op(self, op):
        return self.accept_op(op) or self.fail(f"'{op}'")

    def ident(self):
        if not self.is_ident():
            self.fail("identifier")
        return fold(self.advance())

    def ident_list(self):
        self.expect_op("(")
        names = [self.ident()]
        while self.accept_op(","):
            names.append(self.ident())
        self.expect_op(")")
        return names

    # grammar
    def view(self):
        start = self.expect_kw("CREATE")
        if self.accept_kw("OR"):
            self.expect_kw("REPLACE")
        self.expect_kw("VIEW")
        name = self.name()
        cols = self.ident_list() if self.is_op("(") else None
        self.expect_kw("AS")
        q = self.query()
        if self.peek().kind != "eof" and not self.is_op(";"):
            self.fail("end of statement")
        return View(name, cols, q, start.line, start.col)

    def name(self):
        t = self.peek()
        parts = [self.ident()]
        while self.accept_op("."):
            parts.append(self.ident())
        if len(parts) == 1:
            return Name(None, parts[0], t.line, t.col)
        return Name(parts[-2], parts[-1], t.line, t.col)

    def query(self):
        ctes = []
        if self.accept_kw("WITH"):
            ctes.append(self.cte())
            while self.accept_op(","):
                ctes.append(self.cte())
        selects, ops = [self.select()], []
        while self.accept_kw("UNION"):
            ops.append("UNION ALL" if self.accept_kw("ALL") else "UNION")
            selects.append(self.select())
        return Query(ctes, selects, ops)

    def cte(self):
        t = self.peek()
        name = self.ident()
        cols = self.ident_list() if self.is_op("(") else None
        self.expect_kw("AS")
        self.expect_op("(")
        q = self.query()
        self.expect_op(")")
        return CTE(name, cols, q, t.line, t.col)

    def select(self):
        start = self.expect_kw("SELECT")
        distinct = bool(self.accept_kw("DISTINCT"))
        items = [self.item()]
        while self.accept_op(","):
            items.append(self.item())
        self.expect_kw("FROM")
        sel = Select(items, self.source(), distinct=distinct, line=start.line, col=start.col)
        while self.peek().kind == "kw" and self.peek().value in JOIN_START:
            sel.joins.append(self.join())
        if self.accept_kw("WHERE"):
            sel.where = self.expr()
        if self.accept_kw("GROUP"):
            self.expect_kw("BY")
            sel.group_by = self.expr_list()
        if self.accept_kw("HAVING"):
            sel.having = self.expr()
        if self.accept_kw("ORDER"):
            self.expect_kw("BY")
            sel.order_by = self.order_list()
        return sel

    def expr_list(self):
        out = [self.expr()]
        while self.accept_op(","):
            out.append(self.expr())
        return out

    def order_list(self):
        out = []
        while True:
            out.append(self.expr())
            if not self.accept_kw("ASC"):
                self.accept_kw("DESC")
            if not self.accept_op(","):
                return out

    def item(self):
        t = self.peek()
        if self.accept_op("*"):
            return SelectItem("star", line=t.line, col=t.col)
        # qualifier '.' '*'
        k = 0
        while self.is_ident(k) and self.is_op(".", k + 1):
            k += 2
        if k and self.is_op("*", k):
            parts = []
            while not self.is_op("*"):
                parts.append(self.ident())
                self.expect_op(".")
            self.advance()
            return SelectItem("qstar", qualifier=".".join(parts), line=t.line, col=t.col)
        e = self.expr()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.is_ident():
            alias = self.ident()
        return SelectItem("expr", e, alias, line=t.line, col=t.col)

    def source(self):
        t = self.peek()
        if self.accept_op("("):
            q = self.query()
            self.expect_op(")")
            self.accept_kw("AS")
            return SubquerySource(q, self.ident(), t.line, t.col)
        name = self.name()
        alias = None
        if self.accept_kw("AS"):
            alias = self.ident()
        elif self.is_ident():
            alias = self.ident()
        return TableSource(name, alias)

    def join(self):
        t = self.advance()
        jtype = "INNER"
        if t.value in ("LEFT", "RIGHT", "FULL"):
            jtype = t.value
            self.accept_kw("OUTER")
            self.expect_kw("JOIN")
        elif t.value in ("INNER", "CROSS"):
            jtype = t.value
            self.expect_kw("JOIN")
        src = self.source()
        on = self.expr() if self.accept_kw("ON") else None
        return Join(jtype, src, on)

    # expressions, lowest precedence first
    def expr(self):
        left = self.and_expr()
        while self.is_kw("OR"):
            t = self.advance()
            left = Op("OR", [left, self.and_expr()], t.line, t.col)
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.is_kw("AND"):
            t = self.advance()
            left = Op("AND", [left, self.not_expr()], t.line, t.col)
        return left

    def not_expr(self):
        if self.is_kw("NOT"):
            t = self.advance()
            return Op("NOT", [self.not_expr()], t.line, t.col)
        return self.comparison()

    def comparison(self):
        left = self.additive()
        t = self.peek()
        if t.kind == "op" and t.value in COMPARE:
            self.advance()
            return Op(t.value, [left, self.additive()], t.line, t.col)
        if self.accept_kw("IS"):
            neg = bool(self.accept_kw("NOT"))
            self.expect_kw("NULL")
            return Op("IS NOT NULL" if neg else "IS NULL", [left], t.line, t.col)
        neg = bool(self.is_kw("NOT") and self.peek(1).kind == "kw"
                   and self.peek(1).value in ("IN", "BETWEEN", "LIKE"))
        if neg:
            self.advance()
        prefix = "NOT " if neg else ""
        if self.accept_kw("IN"):
            self.expect_op("(")
            items = self.expr_list()
            self.expect_op(")")
            return Op(prefix + "IN", [left] + items, t.line, t.col)
        if self.accept_kw("BETWEEN"):
            lo = self.additive()
            self.expect_kw("AND")
            return Op(prefix + "BETWEEN", [left, lo, self.additive()], t.line, t.col)
        if self.accept_kw("LIKE"):
            return Op(prefix + "LIKE", [left, self.additive()], t.line, t.col)
        if neg:
            self.fail("IN, BETWEEN or LIKE")
        return left

    def additive(self):
        left = self.mult()
        while self.peek().kind == "op" and self.peek().value in ("+", "-", "||"):
            t = self.advance()
            left = Op(t.value, [left, self.mult()], t.line, t.col)
        return left

    def mult(self):
        left = self.unary()
        while self.peek().kind == "op" and self.peek().value in ("*", "/", "%"):
            t = self.advance()
            left = Op(t.value, [left, self.unary()], t.line, t.col)
        return left

    def unary(self):
        if self.is_op("-") or self.is_op("+"):
            t = self.advance()
            inner = self.unary()
            return inner if t.value == "+" else Op("NEG", [inner], t.line, t.col)
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind in ("number", "string"):
            self.advance()
            return Literal(t.text)
        if self.accept_kw("NULL"):
            return Literal("NULL")
        if self.accept_kw("CASE"):
            return self.case()
        if self.accept_kw("CAST"):
            self.expect_op("(")
            e = self.expr()
            self.expect_kw("AS")
            typ = self.type_name()
            self.expect_op(")")
            return Cast(e, typ)
        if self.accept_op("("):
            e = self.expr()
            self.expect_op(")")
            return e
        if t.kind == "kw" and t.value in ("LEFT", "RIGHT") and self.is_op("(", 1):
            self.advance()
            return self.func_call(t.value.lower())
        if self.is_ident():
            parts = [self.ident()]
            while self.is_op(".") and self.is_ident(1):
                self.advance()
                parts.append(self.ident())
            if self.is_op("("):
                return self.func_call(".".join(parts))
            return ColRef(parts, t.line, t.col)
        self.fail("expression")

    def func_call(self, name):
        self.expect_op("(")
        f = Func(name, [])
        f.distinct = bool(self.accept_kw("DISTINCT"))
        if self.accept_op("*"):
            f.star = True
        elif not self.is_op(")"):
            f.args = self.expr_list()
        self.expect_op(")")
        if self.accept_kw("OVER"):
            self.expect_op("(")
            f.over = []
            if self.peek().kind == "ident" and self.peek().value.upper() == "PARTITION":
                self.advance()
                self.expect_kw("BY")
                f.over += self.expr_list()
            if self.accept_kw("ORDER"):
                self.expect_kw("BY")
                f.over += self.order_list()
            self.expect_op(")")
        return f

    def case(self):
        operand = None if self.is_kw("WHEN") else self.expr()
        whens = []
        while self.accept_kw("WHEN"):
            w = self.expr()
            self.expect_kw("THEN")
            whens.append((w, self.expr()))
        if not whens:
            self.fail("WHEN")
        else_ = self.expr() if self.accept_kw("ELSE") else None
        self.expect_kw("END")
        return Case(operand, whens, else_)

    def type_name(self):
        if not self.is_ident():
            self.fail("type name")
        words = [self.advance().text]
        while self.is_ident():
            words.append(self.advance().text)
        typ = " ".join(words)
        if self.accept_op("("):
            args = [self.number()]
            while self.accept_op(","):
                args.append(self.number())
            self.expect_op(")")
            typ += "(" + ",".join(args) + ")"
        return typ

    def number(self):
        if self.peek().kind != "number":
            self.fail("number")
        return self.advance().text


def parse_view(tokens):
    """Parse one statement's tokens into a View. Raise ParseError on failure."""
    return Parser(tokens).view()
