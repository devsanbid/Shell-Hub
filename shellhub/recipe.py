"""Recipes: one TOML file per upstream repo in recipes/<id>.toml.

A recipe says where to get the repo (pinned commit), which of its files make
up the profile, how to start and stop it, which single-owner daemons it runs
itself, what to remove (anime) and what it needs from Fedora.

Schema (all keys optional unless marked):

    id = "end-4"                    # required, also the file name
    name = "illogical-impulse"      # shown in the UI
    group = "shell"                 # shell | rice | addon | app | component | reference
    parent = ""                     # fork of / add-on for this recipe id
    upstream = "end-4/dots-hyprland"  # required for anything fetched
    commit = "<sha>"                # pinned commit
    license = "GPL-3.0"
    toolkit = "quickshell"
    description = "..."
    status = "draft"                # draft | staged | tested
    delete = ["bin/prebuilt"]       # left out of the staged copy for other reasons
                                    # than anime (prebuilt binaries, installers)

    [[files]]                       # copied into the profile store
    from = "dots/.config/quickshell/ii"   # path in the repo
    to = "quickshell/ii"            # path under ~/.config (or "~/..." for home)

    [hypr]
    from = "dots/.config/hypr"      # the repo's Hyprland config dir ("" = none)
    format = "conf"                 # conf (converted to Lua) | lua | none
    entry = "hyprland.conf"         # main file inside `from`
    common = true                   # load shell-hub's common layer (monitors, input)
    base = "generic"                # instead of `from`: recipes/hypr/<base>/ + generated
                                    # shellhub_profile.lua (binds below + run.start at login)
    lua = "..."                     # extra Lua appended to shellhub_profile.lua
    [[hypr.binds]]                  # binds as data (settings center can edit them)
    mods = "SUPER"
    key = "D"
    cmd = "caelestia shell drawers toggle launcher"   # or dispatch = "hl.dsp.window.close()"
    desc = "Launcher"
    opts = { release = true }       # optional hl.bind options (repeating, locked, release...)

    [run]
    start = ["qs -c ii"]            # run through Hyprland (hl.dsp.exec_cmd)
    stop = ["qs -c ii"]             # program patterns (shellhub/procs.py): every
                                    # long-running process start leaves must match
    env = { QS_CONFIG = "ii" }
    oneshot = []                    # start commands that exit by themselves
    shared = []                     # session services left running on purpose
    [run.spawns]                    # launcher -> what it leaves running (checker only)
    "caelestia shell -d" = "qs -c caelestia -n -d"

    [daemons]                       # what the profile provides itself
    notifications = true
    polkit = false
    idle = true
    wallpaper = true
    clipboard = false
    osd = true
    lock = true
    bar = true

    [anime]                         # removed from the staged copy
    delete = ["dots/.config/quickshell/ii/modules/sidebarLeft/anime"]
    patches = ["end-4/no-booru.patch"]   # in recipes/patches/, applied with patch -p1
    note = "booru sidebar, anime personas"

    [[links]]                       # symlinks an upstream installer would create
    path = "hypr/waybar/config"     # owned-path-relative, inside the profile
    target = "$HOME/.config/hypr/waybar/configs/TOP-Default"

    [deps]
    dnf = []
    copr = [{ repo = "owner/project", packages = [] }]
    local = [{ name = "", method = "pip|cargo|go|npm|cmake", url = "", notes = "" }]
    flatpak = []

    [[settings]]                    # config files the settings center edits
    adapter = "lua_table"           # lua_table | json_file | noctalia (see shellhub/adapters/)
    file = "~/.config/hypr/UserConfigs/niri_options.lua"
                                    # inside an owned path: an inactive profile's
                                    # staged copy is edited instead of the live file
    repo = "common"                 # list it under another (pseudo-)repo; default this recipe
    sections = { look = "Appearance" }   # top-level key -> section (else guessed)
    binds = "binds"                 # lua_table: the keybind list
    bind_disable = ""               # lua_table: field the logic honors to skip a bind
    skip = ["remove"]               # top-level keys not to list
    defaults = "path/defaults.json" # json_file: keys the shell knows but the file lacks

    [[features]]                    # what the settings center lists
    setting = "workspaces.rows"     # dotted key of an adapter feature to describe;
                                    # without it the feature is an info row (read-only)
    id = "booru"
    section = "Wallpapers"          # Keybinds, Workspaces, Windows & tiling, Appearance,
                                    # Bar, Notifications, Wallpapers, Launcher, Lock & idle,
                                    # Screenshots & OCR, Clipboard, Media, Monitors & input,
                                    # Daemons, Other
    title = "..."
    help = "..."
    kind = "toggle|value|number|choice|keybind|color"
    choices = ["dwindle", "master"] # kind = "choice"
    min = 0                         # kind = "number"
    max = 9
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from . import paths

DAEMONS = ("notifications", "polkit", "idle", "wallpaper", "clipboard", "osd", "lock", "bar")
GROUPS = ("shell", "rice", "addon", "app", "component", "reference")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# home folders shared by everything: never a profile's to take over whole
SHARED_HOME = {".config", ".local", ".local/bin", ".local/lib", ".local/share",
               ".local/state", ".cache"}


class RecipeError(ValueError):
    """Recipe data (or a recipe id) shell-hub refuses to act on."""


def check_id(rid: str) -> str:
    """A recipe id is a plain file name: it is joined to the recipe and store
    folders, so "../x" or "a/b" would reach outside them."""
    if not isinstance(rid, str) or not ID_RE.match(rid):
        raise RecipeError(f"bad recipe id {rid!r}: letters, digits and . _ + - only")
    return rid


def check_owned(owned: str) -> str:
    """An owned path ("quickshell/x", or "~/.local/share/x" for home) from a
    recipe or state.json, before anything is linked, moved or staged with it.
    It must name something below ~/.config (or below ~), never ~ or
    ~/.config themselves, a shared folder like ~/.local/share, anything with
    "." or ".." in it, an absolute path, or shell-hub's own folder."""
    if not isinstance(owned, str):
        raise RecipeError(f"bad owned path {owned!r}")
    home = owned.startswith("~/")
    rel = (owned[2:] if home else owned).rstrip("/")
    parts = rel.split("/")
    if (not rel or rel.startswith("/") or "\0" in rel
            or any(p in ("", ".", "..") for p in parts)
            or (home and rel in SHARED_HOME)):
        raise RecipeError(f"bad owned path {owned!r}: it must name a folder or file "
                         f"inside ~/.config (or inside ~ with \"~/\"), without . or ..")
    t = (paths.HOME / rel) if home else (paths.CONFIG / rel)
    if t in (paths.HOME, paths.CONFIG) or t.is_relative_to(paths.ROOT) or paths.ROOT.is_relative_to(t):
        raise RecipeError(f"bad owned path {owned!r}: shell-hub's own folder or one above it")
    return owned


def env_assign(k: str, v) -> str:
    """`K=V` for `env`: the value in double quotes when it needs them, so
    spaces survive and $HOME / $PATH are still expanded by the shell."""
    if not ENV_NAME_RE.match(str(k)):
        raise RecipeError(f"bad [run].env name {k!r}")
    v = str(v)
    if re.fullmatch(r"[A-Za-z0-9_@%+=:,./$-]*", v) and "${" not in v:
        return f"{k}={v}"
    return f'{k}="' + re.sub(r'(["\\`])', r"\\\1", v) + '"'


@dataclass
class Recipe:
    id: str
    data: dict
    path: Path

    def get(self, *keys, default=None):
        d = self.data
        for k in keys:
            if not isinstance(d, dict) or k not in d:
                return default
            d = d[k]
        return d

    @property
    def name(self) -> str:
        return self.data.get("name", self.id)

    @property
    def group(self) -> str:
        return self.data.get("group", "shell")

    @property
    def parent(self) -> str:
        return self.data.get("parent", "")

    @property
    def switchable(self) -> bool:
        return self.group in ("shell", "rice", "profile")

    @property
    def files(self) -> list[dict]:
        return self.data.get("files", [])

    @property
    def hypr(self) -> dict:
        return self.data.get("hypr", {})

    @property
    def start(self) -> list[str]:
        """Start commands, with [run].env prefixed as `env K=V ...`."""
        cmds = self.get("run", "start", default=[]) or []
        env = self.get("run", "env", default={}) or {}
        if env:
            pre = "env " + " ".join(env_assign(k, v) for k, v in env.items()) + " "
            cmds = [pre + c for c in cmds]
        return cmds

    @property
    def stop(self) -> list[str]:
        return self.get("run", "stop", default=[]) or []

    def provides(self, daemon: str) -> bool:
        return bool(self.get("daemons", daemon, default=False))

    @property
    def requires(self) -> list[str]:
        return self.data.get("requires", [])

    def owned_paths(self, _seen: frozenset = frozenset()) -> list[str]:
        """Paths under ~/.config (or ~/ for "~/" ones) this profile symlinks in.
        Includes the paths of `requires` recipes (overlays are layered on them).
        Raises ValueError for a path check_owned refuses."""
        if self.id in _seen:
            raise RecipeError(f"{self.id}: `requires` loops back to itself")
        out = []
        for req in self.requires:
            out += [o for o in load(req).owned_paths(_seen | {self.id}) if o not in out]
        out += [f["to"] for f in self.files if f["to"] not in out]
        if self.hypr.get("format", "none") != "none" or self.hypr.get("base") or self.data.get("adopt"):
            if "hypr" not in out:
                out.append("hypr")
        for p in self.data.get("adopt", []):
            if p not in out:
                out.append(p)
        for p in out:
            try:
                check_owned(p)
            except ValueError as e:
                raise RecipeError(f"{self.id}: {e}") from None
        # a path inside another owned path comes along with its parent's link
        out = [p for p in out if not any(p != q and p.startswith(q.rstrip("/") + "/") for q in out)]
        return out


def load(rid: str) -> Recipe:
    p = paths.RECIPES / f"{check_id(rid)}.toml"
    try:
        fh = open(p, "rb")
    except FileNotFoundError:
        raise FileNotFoundError(2, f"no recipe {rid!r}", str(p)) from None
    with fh:
        data = tomllib.load(fh)
    data.setdefault("id", rid)
    return Recipe(rid, data, p)


def all_recipes() -> list[Recipe]:
    out = []
    for p in sorted(paths.RECIPES.glob("*.toml")):
        try:
            out.append(load(p.stem))
        except Exception as e:  # keep listing the others
            print(f"shell-hub: bad recipe {p.name}: {e}")
    return out
