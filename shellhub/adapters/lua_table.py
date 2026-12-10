"""Lua data tables: a file that is `return { ... }` and nothing else, like
~/.config/hypr/UserConfigs/niri_options.lua and common_options.lua.

Read: `lua` loads the file in an empty environment (so only plain data loads)
and prints it as JSON; luaparse.py parses the source to find where each value
is and the comment above it, which becomes the help text.

Write: only the text of the one value is replaced (exact source positions
from luaparse), so comments, alignment and order survive. Before saving,
the value in the file must still be the one the settings center read (else
the file changed underneath: reload), and the edited text is loaded with
`lua` again and compared with the old table: only the one value may change.
The new file replaces the old one atomically (adapters.atomic_write). A value
that is not a plain scalar (e.g. `"a" .. "b"`) is refused.

Lists of plain values (`{ "a", "b" }`, `{ 0, 5 }`) are edited as a whole
list: items that stay keep their own line and comment, new ones are added
in the list's own layout.

[[settings]] keys this adapter reads:

    adapter = "lua_table"
    file = "~/.config/hypr/UserConfigs/niri_options.lua"
    repo = "common"            # pseudo-repo to list it under (default: the recipe)
    sections = { look = "Appearance" }   # top-level key -> section (else guessed)
    binds = "binds"            # key of the keybind list ({ mods=, key=, desc=, group= } entries)
    bind_disable = "disabled"  # field the logic honors to skip a bind; "" = can't turn binds off
    skip = ["remove"]          # top-level keys not to list
"""
from __future__ import annotations

import copy
import difflib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import atomic_write, check_list, humanize, kind_of, number_bounds, read_text, same, scalar_list
from . import luaparse
from ..registry import Feature, combo, keybind_label, section_of

DUMP = r"""
local path = os.getenv("SHELLHUB_LUA_FILE")
local chunk, err = loadfile(path, "t", {})
if not chunk then io.stderr:write(tostring(err)); os.exit(2) end
local ok, t = pcall(chunk)
if not ok then io.stderr:write("not plain data: " .. tostring(t)); os.exit(3) end
local function isarray(v)
  local n = 0
  for k in pairs(v) do
    if math.type(k) ~= "integer" or k < 1 then return false end
    n = n + 1
  end
  for i = 1, n do if v[i] == nil then return false end end
  return n > 0
end
local map = { ['"'] = '\\"', ['\\'] = '\\\\', ['\n'] = '\\n', ['\t'] = '\\t', ['\r'] = '\\r' }
local function esc(s)
  return '"' .. (s:gsub('[%c"\\]', function(c) return map[c] or string.format('\\u%04x', c:byte()) end)) .. '"'
end
local function enc(v)
  local ty = type(v)
  if ty == "table" then
    if next(v) == nil then return "[]" end
    if isarray(v) then
      local o = {}
      for i = 1, #v do o[i] = enc(v[i]) end
      return "[" .. table.concat(o, ",") .. "]"
    end
    local o = {}
    for k, x in pairs(v) do o[#o + 1] = esc(tostring(k)) .. ":" .. enc(x) end
    return "{" .. table.concat(o, ",") .. "}"
  elseif ty == "string" then return esc(v)
  elseif ty == "number" then
    if math.type(v) == "integer" then return tostring(v) end
    if v ~= v or v == math.huge or v == -math.huge then return "null" end
    return string.format("%.17g", v)
  elseif ty == "boolean" then return tostring(v)
  elseif ty == "nil" then return "null"
  end
  return esc("<" .. ty .. ">")
end
io.write(enc(t))
"""

SCALAR = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|true|false|nil|-?0x[0-9a-fA-F]+|-?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?|-?\.\d+'
_FLOAT_LIT = re.compile(r"-?(\d*\.\d*([eE][-+]?\d+)?|\d+[eE][-+]?\d+)")


# --- loading ----------------------------------------------------------------

def dump(path: str | Path) -> object:
    """The table the file returns, as Python data (arrays become lists)."""
    try:
        # -E: no LUA_INIT / LUA_PATH from the environment (LUA_INIT runs code
        # first and could print into the JSON)
        res = subprocess.run(["lua", "-E", "-e", DUMP], capture_output=True, text=True, timeout=10,
                             env={**os.environ, "SHELLHUB_LUA_FILE": str(path)})
    except FileNotFoundError:
        from .. import distro
        how = ("sudo pacman -S lua" if distro.current() == distro.ARCH else "sudo dnf install lua")
        raise ValueError(f"the `lua` command is needed to read Lua settings files: {how}") from None
    except subprocess.TimeoutExpired:
        raise ValueError(f"lua took too long to load {Path(path).name}") from None
    if res.returncode != 0:
        raise ValueError(f"lua could not load {Path(path).name}: {res.stderr.strip()[:300]}")
    return json.loads(res.stdout)


def dump_text(text: str) -> object:
    with tempfile.NamedTemporaryFile("w", suffix=".lua", prefix="shellhub-check-", delete=False) as fh:
        fh.write(text)
        tmp = fh.name
    try:
        return dump(tmp)
    finally:
        os.unlink(tmp)


# --- source scan ------------------------------------------------------------

@dataclass
class Rec:
    path: tuple
    line: int            # 0-based
    form: str            # scalar | inline | open
    literal: str = ""    # the value's source text
    help: str = ""
    trailing: str = ""
    field: object = None  # luaparse.Field


@dataclass
class Scan:
    recs: list = field(default_factory=list)
    by_path: dict = field(default_factory=dict)
    doc: object = None


_DECOR = re.compile(r"[=\-~#* ]*")


def _line_info(doc) -> tuple[list, list]:
    """Per line: has code?  comment text."""
    n = doc.line_of(len(doc.text)) + 1
    code, comment = [False] * n, [""] * n
    for t in doc.tokens:
        for ln in range(doc.line_of(t.start), doc.line_of(max(t.start, t.end - 1)) + 1):
            code[ln] = True
    for c in doc.comments:
        body = c.text[2:]
        m = re.match(r"\[(=*)\[", body)
        if m:
            body = body[m.end(): len(body) - len(m.group())]
        first = doc.line_of(c.start)
        for k, part in enumerate(body.split("\n")):
            part = part.strip()
            if part and first + k < n:
                comment[first + k] = (comment[first + k] + " " + part).strip()
    return code, comment


def _help_above(code, comment, line) -> str:
    out = []
    for ln in range(line - 1, -1, -1):
        if code[ln] or not comment[ln]:
            break           # code, or a blank line, ends the help block
        if _DECOR.fullmatch(comment[ln]):
            continue
        out.append(comment[ln])
    return " ".join(reversed(out))


def scan(text: str) -> Scan:
    """Every field of every multi-line table, with its form, source text,
    help (comment lines right above it) and trailing comment."""
    doc = luaparse.parse(text)
    code, comment = _line_info(doc)
    out = Scan(doc=doc)

    def walk(tbl, prefix):
        idx = 0
        for f in tbl.fields:
            if f.positional:
                idx += 1
                key = idx
            elif f.key is None:
                continue
            else:
                key = f.key
            path = prefix + (key,)
            v = f.value
            line = doc.line_of(f.start)
            if isinstance(v, luaparse.Table):
                form = "inline" if doc.line_of(v.start) == doc.line_of(v.end - 1) else "open"
            else:
                form = "scalar"
            rec = Rec(path, line, form, text[v.start:v.end], _help_above(code, comment, line),
                      comment[line], f)
            if path in out.by_path:          # a key given twice: Lua keeps the last
                out.recs.remove(out.by_path[path])
            out.recs.append(rec)
            out.by_path[path] = rec
            if form == "open":
                walk(v, path)
    walk(doc.root, ())
    return out


def _plain_list(node) -> bool:
    """A table constructor holding only positional plain scalars."""
    return isinstance(node, luaparse.Table) and all(
        f.positional and isinstance(f.value, luaparse.Scalar) and f.value.kind != "nil"
        for f in node.fields)


# --- values -----------------------------------------------------------------

def get_path(data, path):
    for p in path:
        if isinstance(p, int):
            if not isinstance(data, list) or not 1 <= p <= len(data):
                raise IndexError(p)
            data = data[p - 1]
        else:
            data = data[p]
    return data


def set_path(data, path, value):
    for p in path[:-1]:
        data = data[p - 1] if isinstance(p, int) else data[p]
    last = path[-1]
    if isinstance(last, int):
        data[last - 1] = value
    else:
        data[last] = value


def key_str(path) -> str:
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else (("." if out else "") + str(p))
    return out


def parse_key(s: str) -> tuple:
    out = []
    for part in re.findall(r"\[(\d+)\]|([^.\[\]]+)", s):
        out.append(int(part[0]) if part[0] else part[1])
    return tuple(out)


def to_lua(value, like: str = "") -> str:
    """A Lua literal for a scalar; `like` is the literal it replaces (keeps
    its quote style, and 2 instead of 2.0 where the file had an integer)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("not a finite number")
        if value.is_integer() and like and re.fullmatch(r"-?\d+", like):
            return str(int(value))
        r = repr(value)
        return r if "e" not in r else f"{value:.17f}".rstrip("0")
    if value is None:
        return "nil"
    s = str(value)
    if "\n" in s or "\r" in s:
        raise ValueError("a value on one line only")
    q = "'" if like.startswith("'") else '"'
    out = s.replace("\\", "\\\\").replace(q, "\\" + q)
    return q + re.sub(r"[\x00-\x1f\x7f]", lambda m: "\\%03d" % ord(m.group()), out) + q


# --- read -------------------------------------------------------------------

def read(recipe, spec: dict) -> list[Feature]:
    path = Path(spec.get("path") or os.path.expanduser(spec["file"]))
    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist")
    repo = spec.get("repo") or (recipe.id if recipe else "common")
    text = read_text(path)
    data = dump(path)
    try:
        sc = scan(text)
    except luaparse.LuaSyntaxError as e:
        raise ValueError(f"{path.name}: {e}") from None
    sections = spec.get("sections", {}) or {}
    binds_key = spec.get("binds", "binds")
    disable_field = spec.get("bind_disable", "") or ""
    skip = set(spec.get("skip", []) or [])
    stem = path.stem
    feats: list[Feature] = []
    listed: set = set()

    def base(rec_path, **kw) -> Feature:
        top = rec_path[0]
        sec = section_of(sections[top]) if top in sections else section_of(str(top))
        group = " › ".join(humanize(p) for p in rec_path[:-1] if not isinstance(p, int)) or "Options"
        f = Feature(id=f"{repo}/lua_table/{stem}:{key_str(rec_path)}", title=humanize(rec_path[-1]),
                    section=sec, repo=repo, kind="value", adapter="lua_table",
                    locator={"file": str(path), "path": list(rec_path)}, key=key_str(rec_path),
                    group=group, source=str(path))
        for k, v in kw.items():
            setattr(f, k, v)
        return f

    def list_feature(rec_path, val, **kw) -> Feature:
        return base(rec_path, kind="list", value=list(val), default=list(val),
                    locator={"file": str(path), "path": list(rec_path), "list": True}, **kw)

    def parent_help(p) -> str:
        r = sc.by_path.get(p)
        return r.help if r else ""

    for rec in sc.recs:
        p = rec.path
        if not p or p[0] in skip:
            continue
        if any(p[:i] in listed for i in range(1, len(p))):
            continue  # inside a list or bind already listed as one row
        try:
            val = get_path(data, p)
        except (KeyError, IndexError, TypeError):
            continue  # source and lua disagree: don't offer it
        parent = p[:-1]
        node = rec.field.value
        # keybind entries
        if len(p) == 2 and p[0] == binds_key and isinstance(p[1], int):
            listed.add(p)
            if isinstance(node, luaparse.Table) and isinstance(val, dict) and "key" in val:
                v = {"mods": val.get("mods", ""), "key": val.get("key", "")}
                if disable_field and val.get(disable_field):
                    v["disabled"] = True
                if val.get("submap"):
                    v["submap"] = val["submap"]
                sub = str(val.get("action", ""))
                if val.get("arg") not in (None, ""):
                    sub += f" {val['arg']}"
                feats.append(base(p, title=val.get("desc") or sub or key_str(p), kind="keybind",
                                  section="Keybinds", value=v,
                                  group=humanize(val.get("group", "other")),
                                  subtitle=sub + (f"  — {rec.trailing}" if rec.trailing else ""),
                                  can_disable=bool(disable_field),
                                  locator={"file": str(path), "path": list(p), "field": "",
                                           "disable": disable_field, "ident": _ident(val)}))
            continue
        # a list of plain values: one editable row
        if isinstance(val, list) and not isinstance(p[-1], int) and _plain_list(node) and scalar_list(val):
            listed.add(p)
            feats.append(list_feature(p, val, subtitle=" ".join(x for x in (rec.help, rec.trailing) if x)))
            continue
        if rec.form == "scalar" and isinstance(p[-1], str):
            if isinstance(val, int) and not isinstance(val, bool) and _FLOAT_LIT.fullmatch(rec.literal):
                val = float(val)  # 1.0 in the file stays a float
            kind = kind_of(val)
            f = base(p, kind=kind, value=val, default=val,
                     subtitle=" ".join(x for x in (rec.help, rec.trailing) if x))
            if kind == "number":
                for k, v in number_bounds(val).items():
                    setattr(f, k, v)
                if "." in rec.literal:
                    frac = rec.literal.split(".")[1]
                    f.digits, f.step = max(2, len(frac)), 10 ** -max(1, min(3, len(frac)))
                    f.min, f.max = -100000.0, 100000.0
            if not re.fullmatch(SCALAR, rec.literal) or not isinstance(node, luaparse.Scalar):
                f.readonly, f.reason = True, "not a plain value in the file"
            feats.append(f)
            continue
        if rec.form == "open":
            continue  # a container: its entries are listed on their own
        # one-line table of fields (cursor = { theme = .., size = 24 }, or an
        # entry of a list such as monitors = { { output = .., mode = .. }, .. })
        if rec.form == "inline" and isinstance(val, dict) and val:
            if isinstance(p[-1], int):
                label = next((str(val[k]) for k in ("name", "output", "desc", "id", "title") if k in val), f"#{p[-1]}")
                label = label.removeprefix("desc:")
                grp = f"{humanize(parent[-1])}: {label}"
            else:
                grp = " › ".join(humanize(x) for x in p if not isinstance(x, int))
            first = True
            for rel, fv, sub in _inline_fields(val, node):
                fpath = p + rel
                dotted = f"{key_str(p)}.{'.'.join(rel)}"
                g = " › ".join([grp] + [humanize(x) for x in rel[:-1]])
                if isinstance(fv, list) and scalar_list(fv) and _plain_list(sub):
                    f = list_feature(fpath, fv, group=g)
                elif isinstance(fv, (dict, list)):
                    continue
                else:
                    kind = kind_of(fv)
                    f = base(fpath, kind=kind, value=fv, default=fv, group=g,
                             subtitle=rec.trailing if first else "",
                             locator={"file": str(path), "path": list(fpath[:-1]), "field": rel[-1]})
                    if kind == "number":
                        for k, v in number_bounds(fv).items():
                            setattr(f, k, v)
                    if not isinstance(sub, luaparse.Scalar):
                        f.readonly, f.reason = True, "not a plain value in the file"
                f.id = f"{repo}/lua_table/{stem}:{dotted}"
                f.key = dotted
                first = False
                feats.append(f)
            continue
        # anything else: lists of tables, mixed tables -> one read-only row
        if isinstance(p[-1], int):
            target = parent
            val = get_path(data, target)
            rec_help = parent_help(target)
        else:
            target, rec_help = p, rec.help
        if target in listed or not target:
            continue
        listed.add(target)
        feats.append(base(target, kind="list", value=_show(val), readonly=True,
                          reason="a list or table of tables: edit it in the file",
                          subtitle=rec_help))
    return feats


def _inline_fields(val: dict, node, prefix=()):
    """(relative path, value, source node) of every field of a one-line
    table, nested tables flattened, in source order."""
    order = [f.key for f in node.fields if isinstance(f.key, str)] if isinstance(node, luaparse.Table) else []
    for name in [k for k in order if k in val] + [k for k in val if k not in order]:
        fv = val[name]
        hit = node.get(name) if isinstance(node, luaparse.Table) else None
        sub = hit.value if hit else None
        if isinstance(fv, dict) and fv and isinstance(sub, luaparse.Table):
            yield from _inline_fields(fv, sub, prefix + (name,))
        else:
            yield prefix + (name,), fv, sub


def _ident(entry: dict) -> dict:
    """What tells a bind entry apart besides its combo (to notice a stale index)."""
    return {k: entry.get(k) for k in ("action", "arg", "desc")}


def _show(v) -> str:
    if isinstance(v, list):
        if all(isinstance(x, list) for x in v):
            return "; ".join(" ".join(map(str, x)) for x in v)
        if all(not isinstance(x, (list, dict)) for x in v):
            return ", ".join(map(str, v))
        return f"{len(v)} entries"
    if isinstance(v, dict):
        return ", ".join(f"{k}={v}" for k, v in v.items())
    return str(v)


# --- write ------------------------------------------------------------------

def coerce(feature: Feature, value):
    """The value as it will be stored (registry keeps it as feature.value)."""
    if feature.kind == "keybind":
        v = {k: feature.value[k] for k in ("submap",) if isinstance(feature.value, dict) and k in feature.value}
        v.update(value or {})
        if not v.get("disabled"):
            v.pop("disabled", None)
        return v
    if (feature.locator or {}).get("list"):
        return check_list(value)
    return _coerce(value, feature)


def write(feature: Feature, value, force: bool = False) -> str:
    loc = feature.locator
    path = Path(loc["file"])
    real = Path(os.path.realpath(path))
    text = read_text(real)
    old = dump(real)
    try:
        doc = luaparse.parse(text)
    except luaparse.LuaSyntaxError as e:
        raise ValueError(f"{path.name}: {e}") from None
    p = tuple(loc["path"])
    full = p + (loc["field"],) if loc.get("field") else p
    try:
        current = get_path(old, full)
    except (KeyError, IndexError, TypeError):
        raise ValueError(f"{feature.key} is no longer in {path.name}; reload") from None
    expected = copy.deepcopy(old)
    edits: list[tuple[int, int, str]] = []

    if feature.kind == "keybind":
        edits = _bind_edits(feature, value, doc, text, old, expected, p, force)
    elif loc.get("list"):
        value = coerce(feature, value)
        if not isinstance(feature.value, list) or not same(current, feature.value):
            raise ValueError(f"{feature.title}: the list changed in {path.name} since it was read; reload")
        node = doc.node_at(full)
        if not _plain_list(node):
            raise ValueError(f"{feature.key} is not a plain list in {path.name}; edit it by hand")
        edits = [(node.start, node.end, _list_source(doc, node, current, value))]
        set_path(expected, full, value)
    else:
        node = doc.node_at(full)
        if not isinstance(node, luaparse.Scalar) or node.kind == "nil":
            raise ValueError(f"{feature.key} is not a simple value in {path.name}; edit it by hand")
        if not same(current, feature.value):
            raise ValueError(f"{feature.title} changed in {path.name} since it was read "
                             f"(now {current!r}); reload")
        value = _coerce(value, feature)
        lit = text[node.start:node.end]
        edits = [(node.start, node.end, to_lua(value, lit))]
        set_path(expected, full, value)

    new_text = _apply(text, edits)
    if new_text == text:
        return f"{feature.title}: unchanged"

    def check(tmp: Path):
        if not same(dump(tmp), expected):
            raise ValueError(f"refused: the edit to {feature.key} would change more than that value")
    atomic_write(real, new_text, check)
    return f"{feature.title}: saved to {path.name}"


def _apply(text: str, edits) -> str:
    for s, e, rep in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        text = text[:s] + rep + text[e:]
    return text


def _bind_edits(feature, value, doc, text, old, expected, p, force):
    loc = feature.locator
    path = Path(loc["file"]).name
    node = doc.node_at(p)
    entry = get_path(expected, p)
    if not isinstance(node, luaparse.Table) or not isinstance(entry, dict):
        raise ValueError(f"{feature.title}: the bind is not a table in {path}")
    dis = loc.get("disable") or ""
    have = feature.value if isinstance(feature.value, dict) else {}
    # the entry at this index must still be the bind that was read
    if combo(entry.get("mods", ""), entry.get("key", "")) != combo(have.get("mods", ""), have.get("key", "")) \
            or (dis and bool(entry.get(dis)) != bool(have.get("disabled"))) \
            or ("ident" in loc and not same(_ident(entry), loc["ident"])):
        raise ValueError(f"{feature.title}: the binds in {path} changed since they were read; reload")
    value = dict(value or {})
    if value.get("disabled") and not dis:
        raise ValueError("this file has no way to turn a bind off; rebind it instead")
    if not str(value.get("key", "")).strip():
        raise ValueError("no key given")
    # another enabled bind of this file on the same combo (and submap)?
    if not value.get("disabled") and not force:
        sub = entry.get("submap") or ""
        new = combo(value.get("mods", ""), value.get("key", ""))
        for i, e in enumerate(get_path(old, p[:-1]), 1):
            if i == p[-1] or not isinstance(e, dict) or (dis and e.get(dis)):
                continue
            if combo(e.get("mods", ""), e.get("key", "")) == new and (e.get("submap") or "") == sub:
                raise ValueError(f"{keybind_label(value)} is already bound to "
                                 f"“{e.get('desc') or e.get('action') or i}” in {path}")
    edits = []
    for name in ("mods", "key"):
        f = node.get(name)
        if f is None or not isinstance(f.value, luaparse.Scalar) or f.value.kind != "string":
            raise ValueError(f"{feature.title}: no plain {name} = \"...\" in the entry")
        lit = text[f.value.start:f.value.end]
        edits.append((f.value.start, f.value.end, to_lua(str(value.get(name, "")), lit)))
        entry[name] = str(value.get(name, ""))
    if dis:
        f = node.get(dis)
        if value.get("disabled"):
            if f is not None:
                if not isinstance(f.value, luaparse.Scalar):
                    raise ValueError(f"{feature.title}: {dis} is not a plain value")
                edits.append((f.value.start, f.value.end, "true"))
            else:
                first = node.fields[0].start if node.fields else node.start + 1
                edits.append((first, first, f"{dis} = true, " if node.fields else f" {dis} = true "))
            entry[dis] = True
        elif f is not None:
            edits.append(_field_removal(text, node, f))
            entry.pop(dis, None)
    return edits


def _field_removal(text: str, node, f) -> tuple[int, int, str]:
    """An edit that removes one keyed field and its separator."""
    i = node.fields.index(f)
    if f.sep:
        end = f.sep[1]
        while end < len(text) and text[end] in " \t":
            end += 1
        return (f.start, end, "")
    if i > 0:                                   # last field: drop the separator before it
        prev = node.fields[i - 1]
        return (prev.value.end, f.value.end, "")
    return (f.start, f.value.end, "")


def _scalar_key(v):
    if isinstance(v, bool):
        return ("b", v)
    if isinstance(v, (int, float)):
        return ("n", float(v))
    return ("s", v)


def _list_source(doc, node, old: list, new: list) -> str:
    """New source text for the list constructor `node`, which holds `old`
    (the values lua read), holding `new` instead."""
    text = doc.text
    items = node.items
    lits = [text[f.value.start:f.value.end] for f in items]
    quote = next((x[0] for x in lits if x[:1] in "\"'"), '"')
    int_like = next((x for x in lits if re.fullmatch(r"-?\d+", x)), "")

    def lit(v):
        return to_lua(v, quote if isinstance(v, str) else int_like)

    nl = "\r\n" if "\r\n" in text else "\n"
    open_line, close_line = doc.line_of(node.start), doc.line_of(node.end - 1)
    spans = [(doc.line_of(f.start), doc.line_of((f.sep[1] if f.sep else f.value.end) - 1)) for f in items]
    clean = (open_line != close_line and items
             and spans[0][0] > open_line and spans[-1][1] < close_line
             and all(a[1] < b[0] for a, b in zip(spans, spans[1:])))
    if clean:
        # one item per line: keep each kept item's own line (and comments)
        body = doc.line_span(open_line)[1]
        chunks, pos = [], body
        for (_l0, l1), f in zip(spans, items):
            end = doc.line_span(l1)[1]
            chunks.append((pos, end, f))
            pos = end
        indent = re.match(r"[ \t]*", text[doc.line_span(spans[0][0])[0]:]).group()
        plan = []
        sm = difflib.SequenceMatcher(a=[_scalar_key(x) for x in old],
                                     b=[_scalar_key(x) for x in new], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                plan += [("keep", chunks[i], None) for i in range(i1, i2)]
            elif tag == "replace":
                k = min(i2 - i1, j2 - j1)
                plan += [("edit", chunks[i1 + t], new[j1 + t]) for t in range(k)]
                plan += [("new", None, v) for v in new[j1 + k:j2]]
            elif tag == "insert":
                plan += [("new", None, v) for v in new[j1:j2]]
        out = [text[node.start:body]]
        for n, (what, chunk, v) in enumerate(plan):
            if what == "new":
                out.append(f"{indent}{lit(v)},{nl}")
                continue
            s, e, f = chunk
            vs, ve = f.value.start - s, f.value.end - s
            piece = text[s:e]
            sep = "," if f.sep is None and n < len(plan) - 1 else ""
            middle = lit(v) if what == "edit" else piece[vs:ve]
            out.append(piece[:vs] + middle + sep + piece[ve:])
        out.append(text[pos:node.end])
        return "".join(out)
    if doc.comments_in(node.start, node.end):
        raise ValueError("this list has comments between its items; edit it in the file")
    if open_line == close_line:
        inner = text[node.start + 1:node.end - 1]
        pad = " " if inner[:1] in (" ", "\t") else ""
        return "{" + pad + ", ".join(lit(v) for v in new) + pad + "}" if new else "{}"
    def indent_of(line):
        start = doc.line_span(line)[0]
        ind = re.match(r"[ \t]*", text[start:]).group()
        return ind, start + len(ind)
    close_indent, first = indent_of(close_line)
    if first != node.end - 1:                   # the } is not first on its line
        close_indent = indent_of(open_line)[0]
    indent = close_indent + "  "
    if items:
        ind, first = indent_of(spans[0][0])
        if first == items[0].start:
            indent = ind
    return "{" + nl + "".join(f"{indent}{lit(v)},{nl}" for v in new) + close_indent + "}"


def _coerce(value, feature: Feature):
    old = feature.value
    if isinstance(old, bool):
        if isinstance(value, str):
            if value.strip().lower() in ("true", "false"):
                return value.strip().lower() == "true"
            raise ValueError(f"{feature.title}: true or false")
        return bool(value)
    if isinstance(old, int) and not isinstance(old, bool):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            return int(value) if re.fullmatch(r"-?\d+", value.strip()) else float(value)
        return value
    if isinstance(old, float):
        return float(value)
    return "" if value is None else str(value)
