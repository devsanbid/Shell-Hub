"""JSON config files: Caelestia's ~/.config/caelestia/shell.json,
illogical-impulse's ~/.config/illogical-impulse/config.json and the like.

Nested objects are flattened to dotted ids ("bar.workspaces.shown"); titles
come from the key names. Lists of plain values are edited as a whole list;
lists of objects are shown read-only. A write replaces only the text of the
one value (or adds the key to the deepest object of its path that exists),
so the file's own formatting stays; the result must load as the old data
with that one key changed, else the whole file is written again with its own
indentation (key order is kept). Saved through a temp file and an atomic
rename.

[[settings]] keys this adapter reads:

    adapter = "json_file"
    file = "~/.config/caelestia/shell.json"
    defaults = "recipes/data/x.defaults.json"  # optional: keys the shell has but the
                                               # file doesn't set yet; relative paths are
                                               # project-relative (paths.PROJECT), and
                                               # "upstream/<repo>/..." falls back to the
                                               # install's clone cache; written on first change
    sections = { bar = "Bar" }                 # top-level key -> section (else guessed)
    skip = ["services"]                        # top-level keys not to list
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path

from . import atomic_write, check_list, humanize, kind_of, number_bounds, read_text, same, scalar_list
from .. import paths
from ..registry import Feature, expand, section_of


def _flatten(d: dict, prefix=()) -> list[tuple[tuple, object]]:
    out = []
    for k, v in d.items():
        p = prefix + (k,)
        if isinstance(v, dict) and v:
            out.extend(_flatten(v, p))
        else:
            out.append((p, v))
    return out


def _indent(text: str):
    m = re.search(r"\n([ \t]+)\S", text)
    if not m:
        return 4
    ws = m.group(1)
    return "\t" if ws.startswith("\t") else len(ws)


def defaults_path(spec_value: str) -> Path:
    """A [[settings]] `defaults` path: absolute, ~ or $HOME, or relative to
    the project (never the current directory). upstream/<owner>__<repo>/...
    is the dev clone; an install without it uses the clone cache."""
    dp = expand(spec_value)
    if dp.is_absolute():
        return dp
    p = paths.PROJECT / dp
    if not p.exists() and dp.parts[:1] == ("upstream",) and len(dp.parts) > 1:
        cached = paths.CACHE.joinpath(*dp.parts[1:])
        if cached.exists():
            return cached
    return p


def read(recipe, spec: dict) -> list[Feature]:
    path = Path(spec.get("path") or expand(spec["file"]))
    repo = spec.get("repo") or (recipe.id if recipe else "json")
    data = json.loads(read_text(path)) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    defaults = {}
    if spec.get("defaults"):
        dp = defaults_path(spec["defaults"])
        if dp.exists():
            defaults = json.loads(read_text(dp))
    if not path.exists() and not defaults:
        raise FileNotFoundError(f"{path} does not exist")
    sections = spec.get("sections", {}) or {}
    # a file named after a topic (bar.json, theme.json): its options go there
    file_section = section_of(path.stem)
    skip = set(spec.get("skip", []) or [])
    have = dict(_flatten(data))
    dflt = dict(_flatten(defaults))
    keys = list(have) + [k for k in dflt if k not in have]
    feats = []
    for p in keys:
        if p[0] in skip:
            continue
        # a key the defaults have under a key the file sets to a non-object
        # can't be written; skip it
        if p not in have and any(p[:i] in have for i in range(1, len(p))):
            continue
        val = have.get(p, dflt.get(p))
        kind = kind_of(val)
        dotted = ".".join(map(str, p))
        top = p[0]
        editable_list = kind == "list" and scalar_list(val)
        f = Feature(
            id=f"{repo}/json_file/{path.name}:{dotted}", title=humanize(p[-1]),
            section=(section_of(sections[top]) if top in sections
                     else file_section if file_section != "Other" else section_of(dotted)),
            repo=repo, kind=kind,
            value=list(val) if editable_list else (val if kind != "list" else _show(val)),
            default=dflt.get(p), adapter="json_file", key=dotted,
            group=" › ".join(humanize(x) for x in p[:-1]) or "General",
            locator={"file": str(path), "path": list(p), "list": editable_list},
            subtitle="" if p in have else "default (not set in the file yet)",
            source=str(path))
        if kind == "list" and not editable_list:
            f.readonly, f.reason = True, "a list of objects: edit it in the file"
        if kind == "number":
            for k, v in number_bounds(val).items():
                setattr(f, k, v)
        feats.append(f)
    return feats


def _show(v) -> str:
    if isinstance(v, list) and all(not isinstance(x, (list, dict)) for x in v):
        return ", ".join(map(str, v))
    if isinstance(v, list):
        return f"{len(v)} entries"
    return json.dumps(v)


def coerce(feature: Feature, value):
    value = _coerce(feature, value)
    # NaN and Infinity are not JSON: json.dumps writes them anyway, and the
    # shell's own parser (QML JSON.parse ...) then can't read the file at all
    for x in (value if isinstance(value, list) else [value]):
        if isinstance(x, float) and not math.isfinite(x):
            raise ValueError(f"{feature.title}: not a finite number")
    return value


def _coerce(feature: Feature, value):
    if feature.locator.get("list"):
        return check_list(value)
    old = feature.value
    if isinstance(old, bool):
        if isinstance(value, str):
            if value.strip().lower() not in ("true", "false"):
                raise ValueError(f"{feature.title}: true or false")
            return value.strip().lower() == "true"
        return bool(value)
    if isinstance(old, int) and not isinstance(old, bool):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            v = value.strip()
            return int(v) if re.fullmatch(r"-?\d+", v) else float(v)
        return value
    if isinstance(old, float) and not isinstance(value, bool):
        return float(value)
    if isinstance(old, str):
        return str(value)
    return value


# --- source positions -----------------------------------------------------------
# A small JSON parser that keeps where each value is, so a write replaces only
# that value's text and the rest of a hand-formatted file stays as it was.

_WS = " \t\r\n"
_ATOM = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null|NaN|-?Infinity")


class _Node:
    __slots__ = ("start", "end", "kind", "members", "items")

    def __init__(self, start, kind):
        self.start, self.end, self.kind = start, start, kind
        self.members = []   # obj: [(key, key_start, node)]
        self.items = []     # arr: [node]

    def member(self, key):
        hit = None
        for k, _s, n in self.members:
            if k == key:
                hit = n          # the last one wins, as in json.loads
        return hit


def _parse(text: str) -> _Node:
    i = 0

    def need(ok):
        if not ok:
            raise ValueError(f"unexpected JSON at offset {i}")

    def ws():
        nonlocal i
        while i < len(text) and text[i] in _WS:
            i += 1

    def value() -> _Node:
        nonlocal i
        ws()
        c = text[i]
        if c == "{":
            n = _Node(i, "obj")
            i += 1
            ws()
            if text[i] == "}":
                i += 1
                n.end = i
                return n
            while True:
                ws()
                ks = i
                key, i = json.decoder.scanstring(text, i + 1)
                ws()
                need(text[i] == ":")
                i += 1
                n.members.append((key, ks, value()))
                ws()
                if text[i] == ",":
                    i += 1
                    continue
                need(text[i] == "}")
                i += 1
                n.end = i
                return n
        if c == "[":
            n = _Node(i, "arr")
            i += 1
            ws()
            if text[i] == "]":
                i += 1
                n.end = i
                return n
            while True:
                n.items.append(value())
                ws()
                if text[i] == ",":
                    i += 1
                    continue
                need(text[i] == "]")
                i += 1
                n.end = i
                return n
        n = _Node(i, "atom")
        if c == '"':
            _s, i = json.decoder.scanstring(text, i + 1)
        else:
            m = _ATOM.match(text, i)
            need(m)
            i = m.end()
        n.end = i
        return n

    root = value()
    ws()
    need(i == len(text))
    return root


def _line_indent(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    return re.match(r"[ \t]*", text[start:]).group()


def _render(v, text: str, at: int, multiline: bool, colon: str) -> str:
    """JSON for v, laid out like the file: one line, or indented from the
    line `at` is on."""
    if not multiline or not isinstance(v, (dict, list)) or not v:
        return json.dumps(v, ensure_ascii=False, separators=(", ", colon))
    unit = _indent(text)
    out = json.dumps(v, ensure_ascii=False, indent=unit, separators=(",", colon))
    return out.replace("\n", "\n" + _line_indent(text, at))


def _in_place(text: str, path: list, value) -> str | None:
    """text with the value at path replaced (or added to the deepest object
    on the path that exists), formatting kept; None if it can't tell how."""
    try:
        node = _parse(text)
    except (IndexError, ValueError):
        return None
    colon = ": " if re.search(r'"\s*:\s', text) else ":"
    for n, k in enumerate(path):
        if node.kind != "obj":
            return None
        child = node.member(k)
        if child is None:
            rest = path[n:]
            break
        node = child
    else:
        multiline = "\n" in text[node.start:node.end]   # an empty [] stays on one line
        return text[:node.start] + _render(value, text, node.start, multiline, colon) + text[node.end:]
    for k in reversed(rest[1:]):
        value = {k: value}
    if not node.members:
        return None
    multiline = "\n" in text[node.start:node.end]
    last = node.members[-1]
    if multiline:
        ind = _line_indent(text, last[1])
        member = json.dumps(rest[0], ensure_ascii=False) + colon + _render(value, text, last[1], True, colon)
        return text[:last[2].end] + ",\n" + ind + member + text[last[2].end:]
    member = json.dumps(rest[0], ensure_ascii=False) + colon + _render(value, text, last[1], False, colon)
    return text[:last[2].end] + ", " + member + text[last[2].end:]


def _reads_as(text: str, data) -> bool:
    try:
        return same(json.loads(text), data)
    except ValueError:
        return False


def write(feature: Feature, value) -> str:
    path = Path(feature.locator["file"])
    real = Path(os.path.realpath(path))
    exists = real.exists()
    text = read_text(real) if exists else "{}\n"
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    p = feature.locator["path"]
    value = coerce(feature, value)
    d = data
    for k in p[:-1]:
        if not isinstance(d.get(k), dict):
            if k in d:
                raise ValueError(f"{feature.key}: {k} is not an object in {path.name}")
            d[k] = {}
        d = d[k]
    if feature.locator.get("list"):
        # items are edited by position: the list must still be the one shown
        cur = d.get(p[-1], feature.default)
        if not same(cur, feature.value):
            raise ValueError(f"{feature.title}: the list changed in {path.name} since it was read; reload")
    if p[-1] in d and same(d[p[-1]], value):
        return f"{feature.title}: unchanged"
    d[p[-1]] = value
    out = _in_place(text, p, value)
    if out is None or not _reads_as(out, data):
        # can't edit in place: write the whole file again, same indentation
        if "\n" in text.strip():
            out = json.dumps(data, indent=_indent(text), ensure_ascii=False)
        else:   # a one-line file stays on one line
            compact = re.search(r'[:,]\S', text) and not re.search(r'[:,] ', text)
            out = json.dumps(data, ensure_ascii=False, separators=(",", ":") if compact else None)
        if text.endswith("\n"):
            out += "\n"
    if out == text:
        return f"{feature.title}: unchanged"
    if not exists:
        if not real.parent.is_dir():
            # the shell has never run: create its config dir, but never a
            # profile's dir inside the store (that would look "staged")
            try:
                rel = real.relative_to(paths.STORE)
            except ValueError:
                rel = None
            if rel is not None and not (paths.STORE / rel.parts[0]).is_dir():
                raise ValueError(f"{rel.parts[0]} is not staged")
            real.parent.mkdir(parents=True, exist_ok=True)

    def check(tmp: Path):
        if not same(json.loads(read_text(tmp)), data):
            raise ValueError("refused: the saved file would not read back the same")
    atomic_write(real, out, check)
    return f"{feature.title}: saved to {path.name}"
