"""The settings center's registry: every option and keybind of every repo as
one flat list of Features.

Features come from two places:

  * adapters (shellhub/adapters/), one per config format, pointed at files by
    a recipe's [[settings]] tables (see recipe.py), plus the global ones every
    install has: shell-hub's own daemon toggles and the live Hyprland binds;
  * a recipe's [[features]] tables, which rename, describe or re-section an
    adapter's feature (matched by `setting`), or list a feature with no file
    behind it (read-only, for information).

The GUI's "by section" and "by repo" views are two filters on this list.
"""
from __future__ import annotations

import importlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import paths

SECTIONS = (
    "Keybinds", "Workspaces", "Windows & tiling", "Appearance", "Bar",
    "Notifications", "Wallpapers", "Launcher", "Lock & idle",
    "Screenshots & OCR", "Clipboard", "Media", "Monitors & input", "Daemons",
    "Other",
)
KINDS = ("toggle", "value", "number", "choice", "keybind", "color", "list")
ADAPTERS = ("lua_table", "json_file", "noctalia", "hypr_binds", "daemons", "gpu", "global_settings")


@dataclass
class Feature:
    id: str                     # unique: "<repo>/<adapter>/<key>"
    title: str
    section: str
    repo: str                   # recipe id, or a pseudo-repo: common, noctalia, shell-hub
    kind: str                   # one of KINDS
    value: Any = None
    default: Any = None
    subtitle: str = ""          # help text (from the file's comments, docs ...)
    choices: list = field(default_factory=list)
    adapter: str = ""
    locator: Any = None         # adapter-private: where the value lives
    key: str = ""               # dotted path inside its file, for [[features]] matching
    group: str = ""             # sub-heading inside a section page
    readonly: bool = False
    reason: str = ""            # why it is read-only
    min: float | None = None
    max: float | None = None
    step: float | None = None
    digits: int = 0
    can_disable: bool = False   # keybinds: the file supports turning a bind off
    source: str = ""            # file or command it was read from
    overridden: str = ""        # set when a global value replaces this one (why, in words)

    def matches(self, text: str) -> bool:
        t = text.lower()
        hay = " ".join(str(x) for x in (self.title, self.subtitle, self.key, self.group,
                                         self.section, self.repo, keybind_label(self.value)
                                         if self.kind == "keybind" else self.value))
        return all(w in hay.lower() for w in t.split())


# --- sections ---------------------------------------------------------------

# Keyword -> section, first match wins. Matched against the key path words.
_GUESS = (
    (("keybind", "binds", "bind_behavior", "shortcut"), "Keybinds"),
    (("wallpaper", "backdrop"), "Wallpapers"),
    (("notification", "notifications", "notif", "toast"), "Notifications"),
    (("bar", "dock", "panel", "tray", "widget", "widgets", "notch", "island"), "Bar"),
    (("lock", "lockscreen", "idle", "session", "hypridle", "hyprlock", "power"), "Lock & idle"),
    (("screenshot", "screenshots", "ocr", "screen_record", "recorder"), "Screenshots & OCR"),
    (("clipboard", "cliphist"), "Clipboard"),
    (("media", "audio", "volume", "music", "player", "sound", "mpris"), "Media"),
    (("launcher", "apps", "app", "search", "rofi"), "Launcher"),
    (("workspace", "workspaces", "overview", "scroll_guard"), "Workspaces"),
    (("window", "windows", "tiling", "scrolling", "layout", "dwindle", "master", "gaps"), "Windows & tiling"),
    (("monitor", "monitors", "input", "keyboard", "kb_layout", "cursor", "mouse",
      "touchpad", "display", "misc", "brightness", "nightlight"), "Monitors & input"),
    (("theme", "colors", "colours", "color", "appearance", "look", "animation",
      "animations", "decoration", "font", "shadow", "blur", "rounding", "border",
      "accessibility"), "Appearance"),
    (("daemon", "daemons", "fallback"), "Daemons"),
)


def section_of(name: str) -> str:
    """A section from a section name (case-insensitive) or a key path."""
    for s in SECTIONS:
        if name.lower() == s.lower():
            return s
    # each part of the key as a whole, then its camelCase pieces
    # (nightLight is a word of its own, barColor is bar + color)
    words = []
    for part in re.split(r"[.\-/\s\[\]]+", name):
        if part:
            words.append(part.lower())
            pieces = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", part).lower().split()
            words += pieces if len(pieces) > 1 else []
    for w in words:
        for keys, sec in _GUESS:
            if w in keys or (len(w) > 4 and any(w.startswith(k) for k in keys if len(k) > 4)):
                return sec
    return "Other"


def normalize_section(s: str | None) -> str:
    return s if s in SECTIONS else "Other"


# --- keybind helpers (shared by adapters and the GUI) ----------------------

_MOD_ORDER = ("SUPER", "CTRL", "ALT", "SHIFT")
_MOD_ALIAS = {"MOD4": "SUPER", "WIN": "SUPER", "LOGO": "SUPER", "META": "SUPER",
              "CONTROL": "CTRL", "MOD1": "ALT"}


def norm_mods(mods: str) -> str:
    out = set()
    for m in re.split(r"[\s+_]+", (mods or "").upper()):
        if m:
            out.add(_MOD_ALIAS.get(m, m))
    return " ".join([m for m in _MOD_ORDER if m in out] + sorted(out - set(_MOD_ORDER)))


def combo(mods: str, key: str) -> str:
    """A comparable combo string: 'SUPER SHIFT|k'."""
    k = (key or "").strip()
    k = k.lower() if not k.lower().startswith("code:") else k.lower().replace(" ", "")
    return f"{norm_mods(mods)}|{k}"


def keybind_label(v) -> str:
    if not isinstance(v, dict):
        return str(v or "")
    if v.get("disabled"):
        return "off"
    parts = [m.title() if m != "CTRL" else "Ctrl" for m in norm_mods(v.get("mods", "")).split()]
    key = v.get("key", "")
    pretty = {"code:10": "1", "code:11": "2", "code:12": "3", "code:13": "4", "code:14": "5",
              "code:15": "6", "code:16": "7", "code:17": "8", "code:18": "9", "code:19": "0",
              "mouse_down": "Scroll down", "mouse_up": "Scroll up", "mouse_left": "Tilt left",
              "mouse_right": "Tilt right", "mouse:272": "Left click", "mouse:273": "Right click",
              "mouse:274": "Middle click"}.get(key.lower(), key)
    return "+".join(parts + [pretty]) if pretty else "+".join(parts)


def conflicts(feature: Feature, value: dict, feats: list[Feature]) -> list[Feature]:
    """Other keybind features already on the combo `value`. Only binds that
    are live together count: the same repo (a profile's own binds, plus the
    running Hyprland's binds, which are listed under the active profile)."""
    if not value or value.get("disabled"):
        return []
    c = combo(value.get("mods", ""), value.get("key", ""))
    mine = feature.value if isinstance(feature.value, dict) else {}
    own = combo(mine.get("mods", ""), mine.get("key", "")) if mine else None
    submap = value.get("submap", mine.get("submap")) or ""
    out = []
    for f in feats:
        if f is feature or f.kind != "keybind" or not isinstance(f.value, dict) or f.value.get("disabled"):
            continue
        if f.repo != feature.repo:
            continue
        fc = combo(f.value.get("mods", ""), f.value.get("key", ""))
        if fc != c:
            continue
        # the live bind that *is* this feature (same combo as its current one)
        if f.adapter == "hypr_binds" and fc == own:
            continue
        if (f.value.get("submap") or "") != submap:
            continue
        out.append(f)
    return out


class Conflict(ValueError):
    """A rebind onto a combo another bind already uses."""
    def __init__(self, value: dict, clash: list[Feature]):
        self.clash = clash
        names = "; ".join(f"“{c.title}”" for c in clash[:3]) + (f" and {len(clash) - 3} more" if len(clash) > 3 else "")
        super().__init__(f"{keybind_label(value)} is already used by {names}")


# --- lists -------------------------------------------------------------------

def _item_kind(x) -> str:
    return "bool" if isinstance(x, bool) else "num" if isinstance(x, (int, float)) else "str"


def parse_item(text: str, items: list):
    """A list item typed as text, as the type the list already holds: a
    number in a list of numbers, true/false in a list of booleans, text in a
    list of text. In an empty or mixed list it is guessed."""
    t = text.strip()

    def num():
        if re.fullmatch(r"[-+]?\d+", t):
            return int(t)
        try:
            v = float(t)
        except ValueError:
            raise ValueError(f"“{text}” is not a number") from None
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError(f"“{text}” is not a finite number")
        return v

    def boolean():
        if t.lower() in ("true", "false"):
            return t.lower() == "true"
        raise ValueError(f"“{text}”: true or false")

    kinds = {_item_kind(x) for x in items}
    if kinds == {"num"}:
        return num()
    if kinds == {"bool"}:
        return boolean()
    if kinds == {"str"}:
        return text
    if t.lower() in ("true", "false"):
        return boolean()
    try:
        return num()
    except ValueError:
        return text


def list_label(v) -> str:
    """Short text for a list row's subtitle."""
    if not isinstance(v, list):
        return str(v)
    if not v:
        return "empty"
    shown = ", ".join(str(x) for x in v[:6]) + (" …" if len(v) > 6 else "")
    return f"{len(v)} item{'s' if len(v) != 1 else ''}: {shown}"


# --- recipes and files ------------------------------------------------------

def active_profile() -> str | None:
    from . import switch
    return switch.read_state().get("active")


def expand(p: str) -> Path:
    """~ and $HOME are paths.HOME, ~/.config is paths.CONFIG (XDG_CONFIG_HOME)."""
    p = p.replace("${HOME}", str(paths.HOME)).replace("$HOME", str(paths.HOME))
    if p == "~" or p.startswith("~/"):
        p = str(paths.HOME) + p[1:]
    home_cfg = str(paths.HOME) + "/.config"
    if p == home_cfg or p.startswith(home_cfg + "/"):
        p = str(paths.CONFIG) + p[len(home_cfg):]
    return Path(os.path.expandvars(p))


def resolve_file(r, file: str, active: str | None) -> Path:
    """The file a [[settings]] entry means.

    A path inside one of the recipe's owned paths belongs to that profile:
    for the active profile the live path (a link into the store) is resolved
    now, so a later switch can't make the feature point at another profile's
    file; for an inactive one its staged copy in the store is used, so
    inactive profiles can be configured too. Other paths (shared files such
    as the common layer, or a shell's own ~/.config dir) are used as they are.
    """
    p = expand(file)
    if r is None:
        return p
    from .stage import store_path, target
    for o in r.owned_paths():
        t = target(o)
        try:
            rel = p.relative_to(t)
        except ValueError:
            continue
        if r.id == active:
            return Path(os.path.realpath(p))
        store = paths.STORE / r.id
        if not store.is_dir():
            raise FileNotFoundError(f"{r.id} is not staged yet (shell-hub stage {r.id})")
        sp = store_path(r.id, o) / rel
        real = os.path.realpath(sp)
        if real != str(sp) and not real.startswith(os.path.realpath(store) + "/"):
            raise ValueError(f"{sp} links outside {r.id}'s staged copy ({real}); "
                             f"not editing it while {r.id} is inactive")
        return sp
    if active is not None and r.id != active:
        saved = saved_copy(r.id, p)
        if saved is not None:
            return saved
    return p


def saved_copy(rid: str, p: Path) -> Path | None:
    """The copy the switcher saved of live file `p` when profile `rid` was
    switched away from (runtime.py: files a shell writes outside its own
    folders, such as ambxst's ~/.config/ambxst/config/*.json), or None.
    Edits there are put back in place the next time `rid` is switched to."""
    from . import runtime
    try:
        manifest = runtime_manifest(rid)
    except (OSError, ValueError):
        return None
    for listed in manifest:
        t = runtime.target(listed)
        try:
            rel = p.relative_to(t)
        except ValueError:
            continue
        cand = runtime.runtime_dir() / rid / "files" / listed / rel
        real = os.path.realpath(cand)
        if not real.startswith(os.path.realpath(runtime.runtime_dir() / rid) + "/"):
            return None                 # a link out of the saved copy: not that
        return cand if cand.is_file() else None
    return None


def runtime_manifest(rid: str) -> list[str]:
    import json
    from . import runtime
    m = json.loads((runtime.runtime_dir() / rid / "manifest.json").read_text())
    return sorted((m.get("paths") or {}).keys(), key=len, reverse=True)


def adapter(name: str):
    if name not in ADAPTERS:
        raise KeyError(f"unknown settings adapter {name!r}")
    return importlib.import_module(f".adapters.{name}", __package__)


@dataclass
class Loaded:
    feats: list
    problems: list              # files that are there but couldn't be read
    not_yet: list               # (repo, what): files a shell writes on its first run, unstaged shells
    shell_binds: dict = field(default_factory=dict)  # profile id -> its own binds (profile_binds)


def collect(recipes=None, *, live: bool = True) -> tuple[list[Feature], list[str]]:
    """(features, problems). `live` adds the global adapters (daemons, the
    running Hyprland's binds); tests turn it off. Settings files that don't
    exist yet are not problems (see load_all)."""
    got = load_all(recipes, live=live)
    return got.feats, got.problems


def load_all(recipes=None, *, live: bool = True) -> Loaded:
    """Every feature, plus what couldn't be read. A settings file that
    doesn't exist yet goes to `not_yet`, not `problems`: most shells write
    theirs the first time they run (ambxst's config/*.json, lyne's
    state.json), and a profile that was never staged has no files at all."""
    from . import recipe as recipe_mod
    if recipes is None:
        recipes = recipe_mod.all_recipes()
    active = active_profile() if live else None
    feats: list[Feature] = []
    problems: list[str] = []
    not_yet: list[tuple[str, str]] = []
    seen: dict = {}                 # (adapter, file or repo) -> repos its features got
    for r in recipes:
        repos: set = set()          # repos this recipe's settings are listed under
        for spec in r.data.get("settings", []) or []:
            name = spec.get("adapter", "")
            spec = dict(spec)
            repos.add(spec.get("repo") or r.id)
            try:
                if spec.get("file"):
                    spec["path"] = str(resolve_file(r, spec["file"], active))
                ident = (name, spec.get("path") or spec.get("repo") or r.id)
                if ident in seen:
                    repos |= seen[ident]
                    continue
                seen[ident] = set()
                got = adapter(name).read(r, spec)
            except FileNotFoundError as e:
                not_yet.append((spec.get("repo") or r.id, str(e)))
                continue
            except Exception as e:
                problems.append(f"{spec.get('repo', r.id)}: {name} {spec.get('file', '')}: {e}")
                continue
            seen[ident] = {f.repo for f in got}
            repos |= seen[ident]
            feats.extend(got)
        _apply_features(r, feats, repos)
    if live:
        for name in ("daemons", "gpu", "hypr_binds"):
            try:
                feats.extend(adapter(name).read(None, {"repo": active or "hyprland"}))
            except Exception as e:
                problems.append(f"{name}: {e}")
    feats = _dedupe_live_binds(feats)
    shell_binds: dict = {}
    if live:
        from . import global_layer, profile_binds
        try:
            feats.extend(adapter("global_settings").read(None, {}))
        except Exception as e:
            problems.append(f"global settings: {e}")
        try:
            feats.extend(niri_features())
        except Exception as e:
            problems.append(f"niri: {e}")
        for r in recipes:
            if getattr(r, "switchable", False):
                try:
                    shell_binds[r.id] = profile_binds.binds(r.id)
                except Exception as e:
                    problems.append(f"{r.id}: keybinds: {e}")
        try:
            from . import niri
            if global_layer.path().exists() or niri.installed():
                feats = mark_global(feats, global_layer.load() if global_layer.path().exists() else {},
                                    shell_binds, niri_combos())
        except Exception as e:
            problems.append(f"global settings: {e}")
    from .spelling import american
    for f in feats:
        f.section = normalize_section(f.section)
        # shown text in American spelling; keys keep the shell's own
        f.title, f.subtitle, f.group = american(f.title), american(f.subtitle), american(f.group)
    return Loaded(feats, problems, not_yet, shell_binds)


def profile_repos(r) -> set[str]:
    """The repos whose features a profile uses: its own, the shared files
    its recipe lists (Noctalia for the profiles that run it), the common
    layer unless the profile leaves it out ([hypr] common = false and not
    listed), and shell-hub's own settings. The running Hyprland's binds are
    listed under the active profile's id."""
    out = {r.id, "shell-hub"}
    for spec in r.data.get("settings", []) or []:
        if spec.get("repo"):
            out.add(spec["repo"])
    if r.get("hypr", "common", default=True) is not False:
        out.add("common")
    return out


def features(recipes=None, *, live: bool = True) -> list[Feature]:
    return collect(recipes, live=live)[0]


def _apply_features(r, feats: list[Feature], repos: set | None = None) -> None:
    """A recipe's [[features]]: override an adapter feature or add an info row.
    `setting` matches only features of this recipe's own [[settings]] (or of
    the feature's `repo`), never another recipe's file with the same key."""
    repos = repos if repos is not None else {r.id}
    for spec in r.data.get("features", []) or []:
        setting = spec.get("setting")
        hit = None
        if setting:
            want = {spec["repo"]} if spec.get("repo") else repos
            for f in feats:
                if f.key == setting and (not spec.get("adapter") or spec["adapter"] == f.adapter) \
                        and f.repo in want and f.adapter not in ("recipe", "hypr_binds", "daemons", "gpu"):
                    hit = f
                    break
        if hit:
            for k in ("title", "subtitle", "group", "choices", "min", "max", "step", "digits"):
                if k in spec:
                    setattr(hit, k, spec[k])
            if "help" in spec:
                hit.subtitle = spec["help"]
            if "section" in spec:
                hit.section = section_of(spec["section"])
            if "kind" in spec and spec["kind"] in KINDS:
                hit.kind = spec["kind"]
            continue
        fid = spec.get("id") or setting or spec.get("title", "feature")
        feats.append(Feature(
            id=f"{r.id}/recipe/{fid}", title=spec.get("title", fid),
            subtitle=spec.get("help", spec.get("subtitle", "")),
            section=section_of(spec.get("section", "Other")), repo=r.id,
            kind=spec.get("kind", "value") if spec.get("kind") in KINDS else "value",
            value=spec.get("value", spec.get("default")), default=spec.get("default"),
            choices=spec.get("choices", []), adapter="recipe", key=fid, readonly=True,
            reason=spec.get("reason", "listed by the recipe; no settings file behind it yet"),
            group=spec.get("group", "")))


def _dedupe_live_binds(feats: list[Feature]) -> list[Feature]:
    """Hide a live Hyprland bind when an editable feature of the same
    (active) profile already shows it. Binds of inactive profiles are not
    live, so they never hide one."""
    editable = {(f.repo, combo(f.value.get("mods", ""), f.value.get("key", "")))
                for f in feats if f.kind == "keybind" and f.adapter != "hypr_binds"
                and isinstance(f.value, dict) and not f.value.get("disabled")}
    return [f for f in feats if not (f.adapter == "hypr_binds" and
            (f.repo, combo(f.value.get("mods", ""), f.value.get("key", ""))) in editable)]


def _shown(v) -> str:
    if isinstance(v, bool):
        return "On" if v else "Off"
    if isinstance(v, dict) and "colors" in v:
        return " ".join(str(c) for c in v["colors"])
    return str(v)


def global_combos(g: dict) -> dict[str, dict]:
    """combo -> global bind, for the global binds that are on."""
    out = {}
    for b in g.get("binds") or []:
        if isinstance(b, dict) and b.get("key") and not b.get("disabled"):
            out[combo(b.get("mods", ""), b["key"])] = b
    return out


# the number keys as KoolDots writes them, as their digit, and shifted
NUMBER_KEYS = {f"code:{10 + i}": str((i + 1) % 10) for i in range(10)}
SHIFTED_KEYS = dict(zip(NUMBER_KEYS, ("exclam", "at", "numbersign", "dollar", "percent", "asciicircum",
                                      "ampersand", "asterisk", "parenleft", "parenright")))


def key_variants(mods: str, key: str) -> list[str]:
    """The combos one bind takes (KoolDots' helper and the global layer
    bind a number key as its digit, and with Shift as its symbol too)."""
    out = [combo(mods, key)]
    k = (key or "").strip().lower().replace(" ", "")
    if k in NUMBER_KEYS:
        out.append(combo(mods, NUMBER_KEYS[k]))
        if "SHIFT" in norm_mods(mods).split():
            out.append(combo(mods, SHIFTED_KEYS[k]))
    return out


def niri_features() -> list[Feature]:
    """The Niri page's values and keybinds (common/niri_options.lua), as the
    "niri" repo: no shell's pages show them."""
    from . import niri
    if not (niri.installed() and niri.path().exists()):
        return []
    feats = adapter("lua_table").read(None, {"repo": "niri", "path": str(niri.path()), "binds": "binds",
                                             "bind_disable": "disabled"})
    entries = niri.load().get("binds") or []
    for f in feats:
        f.section = "Niri"
        path = (f.locator or {}).get("path") or []
        if f.kind == "keybind" and len(path) == 2 and path[0] == "binds" and isinstance(path[1], int):
            e = entries[path[1] - 1] if 0 < path[1] <= len(entries) else {}      # Lua counts from 1
            e = e if isinstance(e, dict) else {}
            # the feature it belongs to (the page's cards), and what it does
            f.group = e.get("feature") or "workspaces"
            f.locator["niri"] = {"action": e.get("action", ""), "group": e.get("group", "")}
    return feats


def niri_combos() -> dict[str, str]:
    """combo -> why a shell's own keybind there is replaced, for the Niri
    features that are on."""
    from . import niri
    data = niri.load()
    on = niri.features(data)
    out: dict[str, str] = {}
    if on.get("workspaces"):
        for c in data.get("unbind_with_workspaces") or []:
            if isinstance(c, list) and len(c) >= 2 and all(isinstance(x, str) for x in c[:2]):
                for v in key_variants(c[0], c[1]):
                    out[v] = "Off while Niri workspaces are on (9 rows per monitor; Niri page)"
    for b in data.get("binds") or []:
        if not isinstance(b, dict) or not b.get("key") or b.get("disabled"):
            continue
        if not on.get(b.get("feature") or "workspaces"):
            continue
        for v in key_variants(b.get("mods", ""), b["key"]):
            out[v] = f"Replaced by the Niri keybind “{b.get('desc') or b.get('action', '')}” (Niri page)"
    return out


def mark_global(feats: list[Feature], g: dict, shell_binds: dict | None = None,
                niri: dict | None = None) -> list[Feature]:
    """Mark what the global layer replaces (Feature.overridden, a red row in
    the settings center):

    - a setting in a Hyprland config table (lua_table) that is an option
      the global layer sets (its key path ends in the option's:
      "general.gaps_in");
    - a keybind on a global bind's keys (global submap). A live Hyprland
      bind on those keys is the global bind itself and is grouped as one.

    `shell_binds` (profile id -> profile_binds.binds) adds a read-only row
    for each of a shell's own binds a global bind replaces that no feature
    shows yet, so a shell's Keybinds page lists what it lost.

    `niri` (niri_combos()) does the same for the Niri features' keys; a
    global bind on the same keys wins (the global layer binds last)."""
    from . import global_layer
    from .profile_binds import title as bind_title
    opts = global_layer.hypr_options(g)
    by_path = {tuple(global_layer.option_path(n)): n for n in opts}
    gb = global_combos(g)
    niri = niri or {}

    def gname(b):
        return b.get("desc") or global_layer.bind_summary(b)
    why = dict(niri)
    why.update({c: f"Replaced by the global keybind “{gname(b)}”" for c, b in gb.items()})
    for f in feats:
        if f.repo in ("global", "niri"):
            continue
        if f.kind == "keybind":
            v = f.value if isinstance(f.value, dict) else {}
            c = next((x for x in key_variants(v.get("mods", ""), v.get("key", "")) if x in why), None)
            if v.get("submap") or v.get("disabled") or c is None:
                continue
            if f.adapter == "hypr_binds":
                if c in gb:
                    f.group = "Global keybinds"
                    f.reason = "a global keybind: change it on the Global page"
                else:
                    f.group = "Niri keybinds"
                    f.reason = "a Niri keybind: change it on the Niri page"
            else:
                f.overridden = why[c]
            continue
        # only Hyprland's own config tables: a shell's JSON can hold Hyprland
        # option names for its own use (caelestia's game mode sets them)
        if f.adapter != "lua_table":
            continue
        parts = tuple(p for p in re.split(r"[.:]", f.key or "") if p)
        for n in range(len(parts), 1, -1):
            name = by_path.get(parts[-n:])
            if name:
                f.overridden = f"Every shell uses {_shown(opts[name])} (Global page: {name})"
                break
    _mark_wallpaper(feats, g)
    for rid, binds in (shell_binds or {}).items():
        shown = {combo(f.value.get("mods", ""), f.value.get("key", "")) for f in feats
                 if f.repo == rid and f.kind == "keybind" and f.adapter != "hypr_binds"
                 and isinstance(f.value, dict) and not f.value.get("submap")}
        added = set()
        for b in binds:
            c = combo(b.get("mods", ""), b.get("key", ""))
            if b.get("submap") or c not in why or c in shown or (c, bind_title(b)) in added:
                continue
            added.add((c, bind_title(b)))
            feats.append(Feature(
                id=f"{rid}/profile_binds/{c}/{len(added)}", title=bind_title(b),
                subtitle=b.get("action", "") if b.get("desc") else "", section="Keybinds", repo=rid,
                kind="keybind", value={"mods": b.get("mods", ""), "key": b.get("key", "")},
                adapter="profile_binds", key=f"{b.get('mods', '')}+{b.get('key', '')}",
                group="Live in Hyprland", readonly=True,
                reason="set in the shell's own config", source="the profile's Hyprland config",
                overridden=why[c]))
    return feats


def _mark_wallpaper(feats: list[Feature], g: dict) -> None:
    """Shells' own wallpaper and color settings the global layer replaces
    (data/shell_wallpapers.toml replaces_*)."""
    try:
        from .wallpaper import specs
        data = specs()
    except (OSError, ValueError):
        return
    w = g.get("wallpaper") or {}
    hexc = g.get("accent") or ""
    why = {}
    for rid, s in data.items():
        if s.get("set") and w.get("per_shell", True) is not False:
            for k in s.get("replaces_picture", []):
                why[(rid, k)] = "shell-hub shows this shell its own picture (Global page)"
        if hexc and s.get("accent"):
            for k in s.get("replaces_accent", []):
                why[(rid, k)] = f"every shell's colors come from {hexc} (Global page)"
        if w.get("change") in ("random", "order") and s.get("set"):
            for k in s.get("replaces_changer", []):
                why[(rid, k)] = f"the global changer picks a new picture every {w.get('every_min', 30)} min"
    for f in feats:
        reason = why.get((f.repo, f.key))
        if reason and not f.overridden:
            f.overridden = reason[:1].upper() + reason[1:]


def write(feature: Feature, value, *, feats: list[Feature] | None = None, force: bool = False) -> str:
    """Apply a value through the feature's adapter. Returns a short message.

    A keybind moved onto a combo another live bind of the same profile uses
    (see conflicts(); `feats` is the list to check against) raises Conflict
    unless `force` is set, so a collision is never created silently. The
    adapter checks its own file again at write time."""
    if feature.readonly:
        raise PermissionError(feature.reason or "read-only")
    mod = adapter(feature.adapter)
    if hasattr(mod, "coerce"):
        value = mod.coerce(feature, value)
    if feature.kind == "keybind":
        if not force:
            clash = conflicts(feature, value, feats or [])
            if clash:
                raise Conflict(value, clash)
        msg = mod.write(feature, value, force=force)
    else:
        msg = mod.write(feature, value)
    feature.value = value
    return msg or f"{feature.title}: saved"
