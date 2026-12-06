"""Tokenize the SQL subset. Each token keeps its line and column (1-based)."""
from dataclasses import dataclass

KEYWORDS = {
    "CREATE", "OR", "REPLACE", "VIEW", "AS", "WITH", "SELECT", "DISTINCT", "FROM",
    "WHERE", "GROUP", "BY", "HAVING", "ORDER", "ASC", "DESC", "UNION", "ALL", "JOIN",
    "INNER", "LEFT", "RIGHT", "FULL", "OUTER", "CROSS", "ON", "AND", "NOT", "IS",
    "NULL", "IN", "BETWEEN", "LIKE", "CASE", "WHEN", "THEN", "ELSE", "END", "CAST", "OVER",
}
TWO_CHAR_OPS = ("<>", "!=", "<=", ">=", "||")
ONE_CHAR_OPS = set("=<>+-*/%(),.;")


@dataclass(frozen=True)
class Token:
    kind: str   # ident, qident, number, string, op, kw, error, eof
    value: str  # keyword in upper case, identifier as written, inner text of quotes
    text: str   # the source text of the token
    line: int
    col: int

    def show(self):
        return "end of file" if self.kind == "eof" else f"'{self.text}'"


def tokenize(src):
    """Return the list of tokens of src. The last token has kind 'eof'."""
    toks = []
    i, line, col, n = 0, 1, 1, len(src)

    def move(j):
        # Advance the position to index j and update line and column.
        nonlocal i, line, col
        seg = src[i:j]
        nl = seg.count("\n")
        if nl:
            line += nl
            col = len(seg) - seg.rfind("\n")
        else:
            col += len(seg)
        i = j

    while i < n:
        ch = src[i]
        start_line, start_col = line, col
        if ch in " \t\r\n\f\v":
            move(i + 1)
            continue
        if src.startswith("--", i):
            j = src.find("\n", i)
            move(n if j < 0 else j)
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j < 0:
                toks.append(Token("error", "unterminated comment", src[i:i + 2], line, col))
                move(n)
            else:
                move(j + 2)
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] in "_$#"):
                j += 1
            word = src[i:j]
            up = word.upper()
            kind = "kw" if up in KEYWORDS else "ident"
            toks.append(Token(kind, up if kind == "kw" else word, word, line, col))
            move(j)
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i
            while j < n and src[j].isdigit():
                j += 1
            if j < n and src[j] == "." and j + 1 < n and src[j + 1].isdigit():
                j += 1
                while j < n and src[j].isdigit():
                    j += 1
            if j < n and src[j] in "eE" and j + 1 < n and (src[j + 1].isdigit() or
                                                          (src[j + 1] in "+-" and j + 2 < n and src[j + 2].isdigit())):
                j += 2
                while j < n and src[j].isdigit():
                    j += 1
            toks.append(Token("number", src[i:j], src[i:j], line, col))
            move(j)
            continue
        if ch in "'\"[":
            close = "]" if ch == "[" else ch
            kind = "string" if ch == "'" else "qident"
            j, buf = i + 1, []
            while j < n:
                if src[j] == close:
                    if j + 1 < n and src[j + 1] == close:
                        buf.append(close)
                        j += 2
                        continue
                    break
                buf.append(src[j])
                j += 1
            if j >= n:
                toks.append(Token("error", "unterminated " + ("string" if kind == "string" else "quoted identifier"),
                                  ch, start_line, start_col))
                move(n)
                continue
            toks.append(Token(kind, "".join(buf), src[i:j + 1], line, col))
            move(j + 1)
            continue
        if src[i:i + 2] in TWO_CHAR_OPS:
            toks.append(Token("op", src[i:i + 2], src[i:i + 2], line, col))
            move(i + 2)
            continue
        if ch in ONE_CHAR_OPS:
            toks.append(Token("op", ch, ch, line, col))
            move(i + 1)
            continue
        toks.append(Token("error", f"unknown character '{ch}'", ch, line, col))
        move(i + 1)
    toks.append(Token("eof", "", "", line, col))
    return toks


def split_statements(tokens):
    """Split tokens at ';'. Each statement ends with its ';' token or the eof token."""
    stmts, cur = [], []
    for t in tokens:
        if t.kind == "eof":
            if cur:
                stmts.append(cur + [t])
            break
        cur.append(t)
        if t.kind == "op" and t.value == ";":
            if len(cur) > 1:
                stmts.append(cur)
            cur = []
    return stmts
