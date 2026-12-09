"""A small parser for Lua data files (`return { ... }`) that keeps the source
position of every value, so the lua_table adapter can replace exactly one
value's text and leave comments, spacing and order alone.

It understands the whole Lua lexer (short and long strings, escapes, long
comments, numbers) but only the table-constructor part of the grammar: a
value is a table, a plain scalar (string, number, negative number, true,
false, nil) or "an expression" (anything else, e.g. `"a" .. "b"`), which is
kept as one opaque span.

    doc = parse(text)
    node = doc.node_at(("look", "shadow", "range"))   # Scalar / Table / Expr
    text[node.start:node.end]                          # its source text
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field


class LuaSyntaxError(ValueError):
    pass


# --- lexer ------------------------------------------------------------------

@dataclass
class Tok:
    kind: str        # name | string | number | op | comment
    text: str
    start: int
    end: int


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"0[xX](?:[0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?|\.[0-9a-fA-F]+)(?:[pP][+-]?\d+)?"
                     r"|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_LONG_OPEN = re.compile(r"\[(=*)\[")
_OPS = ("...", "..", "==", "~=", "<=", ">=", "//", "::", "<<", ">>")
_SPACE = " \t\r\n\v\f"
_DIGITS = "0123456789"


def _long_bracket_end(text: str, i: int, level: int, what: str) -> int:
    close = "]" + "=" * level + "]"
    j = text.find(close, i)
    if j < 0:
        raise LuaSyntaxError(f"unfinished long {what}")
    return j + len(close)


def tokenize(text: str) -> list[Tok]:
    out: list[Tok] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in _SPACE:
            i += 1
            continue
        if text.startswith("--", i):
            m = _LONG_OPEN.match(text, i + 2)
            if m:
                end = _long_bracket_end(text, m.end(), len(m.group(1)), "comment")
            else:
                end = text.find("\n", i)
                end = n if end < 0 else end
            out.append(Tok("comment", text[i:end], i, end))
            i = end
            continue
        if c in "\"'":
            j = i + 1
            while True:
                if j >= n or text[j] in "\r\n":
                    raise LuaSyntaxError("unfinished string")
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c:
                    j += 1
                    break
                j += 1
            out.append(Tok("string", text[i:j], i, j))
            i = j
            continue
        if c == "[":
            m = _LONG_OPEN.match(text, i)
            if m:
                end = _long_bracket_end(text, m.end(), len(m.group(1)), "string")
                out.append(Tok("string", text[i:end], i, end))
                i = end
                continue
        if c in _DIGITS or (c == "." and i + 1 < n and text[i + 1] in _DIGITS):
            m = _NUMBER.match(text, i)
            out.append(Tok("number", m.group(), i, m.end()))
            i = m.end()
            continue
        m = _NAME.match(text, i)
        if m:
            out.append(Tok("name", m.group(), i, m.end()))
            i = m.end()
            continue
        op = next((o for o in _OPS if text.startswith(o, i)), c)
        out.append(Tok("op", op, i, i + len(op)))
        i += len(op)
    return out


_ESC = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
        "\\": "\\", '"': '"', "'": "'", "\n": "\n"}


def string_value(lit: str) -> str:
    """The value of a Lua string literal (short or long)."""
    m = _LONG_OPEN.match(lit)
    if m:
        body = lit[m.end(): len(lit) - len(m.group())]
        return body[1:] if body.startswith("\n") else body
    body, out, i = lit[1:-1], [], 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        nx = body[i + 1]
        if nx in _ESC:
            out.append(_ESC[nx])
            i += 2
        elif nx == "x":
            out.append(chr(int(body[i + 2:i + 4], 16)))
            i += 4
        elif nx == "z":
            i += 2
            while i < len(body) and body[i] in _SPACE:
                i += 1
        elif nx == "u":
            j = body.index("}", i)
            out.append(chr(int(body[i + 3:j], 16)))
            i = j + 1
        elif nx in _DIGITS:
            m = re.match(r"\d{1,3}", body[i + 1:])
            out.append(chr(int(m.group())))
            i += 1 + len(m.group())
        else:
            raise LuaSyntaxError(f"invalid escape \\{nx}")
    return "".join(out)


# --- tree -------------------------------------------------------------------

@dataclass
class Scalar:
    start: int
    end: int
    kind: str        # string | number | bool | nil


@dataclass
class Expr:
    start: int
    end: int


@dataclass
class Field:
    key: object      # str, int, or None (a computed key)
    positional: bool
    start: int       # where the field starts (its key, or the value)
    value: object    # Scalar | Table | Expr
    sep: tuple | None = None   # (start, end) of the , or ; after it

    @property
    def end(self) -> int:
        return self.value.end


@dataclass
class Table:
    start: int       # the {
    end: int         # after the }
    fields: list = field(default_factory=list)

    @property
    def items(self) -> list:
        return [f for f in self.fields if f.positional]

    def get(self, key):
        if isinstance(key, int) and not isinstance(key, bool):
            hit = None
            for f in self.fields:               # an explicit [n] = wins over position n
                if not f.positional and f.key == key:
                    hit = f
            if hit:
                return hit
            items = self.items
            return items[key - 1] if 1 <= key <= len(items) else None
        hit = None
        for f in self.fields:                   # the last one wins, as in Lua
            if not f.positional and f.key == key:
                hit = f
        return hit


@dataclass
class Doc:
    text: str
    root: Table
    tokens: list
    comments: list
    _lines: list = field(default_factory=list)

    def __post_init__(self):
        self._lines = [0] + [m.end() for m in re.finditer(r"\n", self.text)]

    def line_of(self, pos: int) -> int:
        """0-based line number of a text offset."""
        return bisect.bisect_right(self._lines, pos) - 1

    def line_span(self, line: int) -> tuple[int, int]:
        """(start, end) of a line, the end after its newline."""
        s = self._lines[line]
        e = self._lines[line + 1] if line + 1 < len(self._lines) else len(self.text)
        return s, e

    def field_at(self, path) -> Field | None:
        node, f = self.root, None
        for k in path:
            if not isinstance(node, Table):
                return None
            f = node.get(k)
            if f is None:
                return None
            node = f.value
        return f

    def node_at(self, path):
        if not path:
            return self.root
        f = self.field_at(path)
        return f.value if f else None

    def comments_in(self, start: int, end: int) -> list:
        return [c for c in self.comments if start <= c.start < end]


# --- parser -----------------------------------------------------------------

class _Parser:
    def __init__(self, text: str):
        self.text = text
        toks = tokenize(text)
        self.comments = [t for t in toks if t.kind == "comment"]
        self.toks = [t for t in toks if t.kind != "comment"]
        self.i = 0

    def peek(self, k: int = 0) -> Tok | None:
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else None

    def take(self) -> Tok:
        t = self.peek()
        if t is None:
            raise LuaSyntaxError("unexpected end of file")
        self.i += 1
        return t

    def expect(self, text: str) -> Tok:
        t = self.take()
        if t.text != text or t.kind not in ("op", "name"):
            raise LuaSyntaxError(f"expected {text!r} at offset {t.start}, found {t.text!r}")
        return t

    def is_op(self, t: Tok | None, *ops) -> bool:
        return t is not None and t.kind == "op" and t.text in ops

    def chunk(self) -> Table:
        t = self.peek()
        if t is None or t.kind != "name" or t.text != "return":
            raise LuaSyntaxError("not a plain `return { ... }` data file")
        self.take()
        if not self.is_op(self.peek(), "{"):
            raise LuaSyntaxError("not a plain `return { ... }` data file")
        root = self.table()
        if self.is_op(self.peek(), ";"):
            self.take()
        if self.peek() is not None:
            raise LuaSyntaxError(f"unexpected {self.peek().text!r} after the returned table")
        return root

    def table(self) -> Table:
        open_ = self.expect("{")
        tbl = Table(open_.start, open_.end)
        while not self.is_op(self.peek(), "}"):
            t = self.peek()
            if t is None:
                raise LuaSyntaxError("unclosed {")
            start = t.start
            if self.is_op(t, "["):
                self.take()
                k = self.expr()
                self.expect("]")
                self.expect("=")
                f = Field(self._key(k), False, start, self.value())
            elif t.kind == "name" and self.is_op(self.peek(1), "="):
                self.take()
                self.take()
                f = Field(t.text, False, start, self.value())
            else:
                f = Field(None, True, start, self.value())
            if self.is_op(self.peek(), ",", ";"):
                s = self.take()
                f.sep = (s.start, s.end)
                tbl.fields.append(f)
            else:
                tbl.fields.append(f)
                if not self.is_op(self.peek(), "}"):
                    nxt = self.peek()
                    raise LuaSyntaxError(f"expected , or }} at offset {nxt.start if nxt else len(self.text)}")
        close = self.take()
        tbl.end = close.end
        return tbl

    def _key(self, node):
        if isinstance(node, Scalar):
            lit = self.text[node.start:node.end]
            if node.kind == "string":
                return string_value(lit)
            if node.kind == "number" and re.fullmatch(r"\d+", lit):
                return int(lit)
        return None

    def value(self):
        if self.is_op(self.peek(), "{"):
            return self.table()
        return self.expr()

    def expr(self):
        """Tokens up to the next , ; } ] or = at depth 0."""
        first = self.peek()
        if first is None:
            raise LuaSyntaxError("missing value")
        depth, toks = 0, []
        while True:
            t = self.peek()
            if t is None:
                break
            if depth == 0 and self.is_op(t, ",", ";", "}", "]", "="):
                break
            if self.is_op(t, "(", "[", "{"):
                depth += 1
            elif self.is_op(t, ")", "]", "}"):
                depth -= 1
            toks.append(self.take())
        if not toks:
            raise LuaSyntaxError(f"missing value at offset {first.start}")
        start, end = toks[0].start, toks[-1].end
        if len(toks) == 1:
            t = toks[0]
            if t.kind == "string":
                return Scalar(start, end, "string")
            if t.kind == "number":
                return Scalar(start, end, "number")
            if t.kind == "name" and t.text in ("true", "false"):
                return Scalar(start, end, "bool")
            if t.kind == "name" and t.text == "nil":
                return Scalar(start, end, "nil")
        if len(toks) == 2 and self.is_op(toks[0], "-") and toks[1].kind == "number" \
                and toks[1].start == toks[0].end:
            return Scalar(start, end, "number")
        return Expr(start, end)


def parse(text: str) -> Doc:
    p = _Parser(text)
    root = p.chunk()
    return Doc(text, root, p.toks, p.comments)
