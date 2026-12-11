"""What the GUI installer will do, as plain data. No GTK and no side effects
here, so it can be tested and shown (Review page, --dry-run, "copy commands").

    catalog(recipes)                 -> what the pick pages list
    load_policy()                    -> COPR allowlist, renames, skips, keep-list
                                        (data/installer_extras.toml)
    build_plan(recipes, extras, ...) -> ordered Steps (privileged ones grouped,
                                        so one pkexec runs them all)
    render_root_script(plan, ...)    -> the bash script pkexec runs
    commands_text(plan)              -> the same plan as copy-pasteable commands
    merge_record(...)                -> installed.json after an install
    uninstall_plan(...) / forget()   -> --uninstall, and the record after it

Order of an install: user extras (backup, Flathub remote) -> [root: extras,
new COPRs each enabled *and* limited in one step, quickshell -> quickshell-git
on its own, the main dnf install] -> ~/.local builds -> Hyprland plugins
(data/plugins.toml, built once their packages are in) -> Flatpaks -> staging
-> `shell-hub setup` (as the user, never root).
"""
from __future__ import annotations

import fnmatch
import os
import re
import shlex
import subprocess
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import arch, deps, distro, paths
from .recipe import Recipe

SWITCHABLE = ("shell", "rice", "profile")
STEP_MARK = "::shellhub-step"          # lines the root script prints for the GUI
QS, QSG = "quickshell", "quickshell-git"
FLATHUB_URL = "https://dl.flathub.org/repo/flathub.flatpakrepo"
DNF_PROTECTED_DEFAULT = "dnf5,glob:/etc/dnf/protected.d/*.conf"


def extras_file() -> Path:
    return paths.PROJECT / "data" / "installer_extras.toml"


# ---------------------------------------------------------------- catalog

@dataclass
class Entry:
    recipe: Recipe
    children: list["Entry"] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.recipe.id


def catalog(recipes: list[Recipe]) -> dict:
    """{"switchable": {group: [Entry]}, "addons": {parent_id: [Recipe]}, "apps": [Recipe]}.

    Forks are nested under their top-most switchable ancestor (one level deep in
    the UI); a fork whose parent is not listed is shown at the top level.
    """
    sw = {r.id: r for r in recipes if r.group in SWITCHABLE}

    def root_of(r: Recipe) -> str:
        seen, cur = {r.id}, r
        while cur.parent and cur.parent in sw:
            if cur.parent in seen:      # parent cycle: show it at the top level
                return r.id
            seen.add(cur.parent)
            cur = sw[cur.parent]
        return cur.id

    entries: dict[str, Entry] = {}
    for rid in sorted(sw):
        if root_of(sw[rid]) == rid:
            entries[rid] = Entry(sw[rid])
    for rid in sorted(sw):
        root = root_of(sw[rid])
        if root != rid:
            entries[root].children.append(Entry(sw[rid]))
    groups: dict[str, list[Entry]] = {}
    for e in entries.values():
        groups.setdefault(e.recipe.group, []).append(e)
    for g in groups.values():
        g.sort(key=lambda e: e.recipe.name.lower())
        for e in g:
            e.children.sort(key=lambda c: c.recipe.name.lower())
    addons: dict[str, list[Recipe]] = {}
    for r in recipes:
        if r.group == "addon":
            addons.setdefault(r.parent, []).append(r)
    for v in addons.values():
        v.sort(key=lambda r: r.name.lower())
    apps = sorted((r for r in recipes if r.group == "app"), key=lambda r: r.name.lower())
    return {"switchable": {g: groups[g] for g in SWITCHABLE if g in groups},
            "addons": addons, "apps": apps}


def screenshot(rid: str, recipes_dir: Path | None = None) -> Path | None:
    p = (recipes_dir or paths.RECIPES) / "screens" / f"{rid}.png"
    return p if p.is_file() else None


def status(r: Recipe) -> str:
    s = r.data.get("status", "draft")
    return s if s in ("draft", "staged", "tested") else "draft"


def in_store(rid: str, store: Path | None = None) -> bool:
    return ((store or paths.STORE) / rid / "manifest.json").is_file() or \
        ((store or paths.STORE) / rid).is_dir()


def matches(r: Recipe, query: str) -> bool:
    q = query.strip().lower()
    if not q:
        return True
    hay = " ".join(str(r.data.get(k, "")) for k in
                   ("id", "name", "description", "toolkit", "license", "upstream")).lower()
    return all(w in hay for w in q.split())


# ---------------------------------------------------------------- extras + policy

def _load_toml(path: Path | None) -> dict:
    try:
        with open(path or extras_file(), "rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}


def load_extras(path: Path | None = None) -> list[dict]:
    """The extras file's extras; with the real file, also one extra per
    Hyprland plugin shell-hub can build (plugin_extras)."""
    extras = _load_toml(path).get("extra", [])
    return extras + plugin_extras() if path is None else extras


def distro_name(d: str | None = None) -> str:
    """'fedora' / 'arch' / 'unknown' for the running system (or a given id)."""
    return d or distro.current()


def extras_for(extras: list[dict], d: str | None = None) -> list[dict]:
    """The extras that apply here: an extra with `systems = ["fedora"]` (or
    ["arch"]) is only offered on those systems; without `systems` it is
    offered everywhere."""
    d = distro_name(d)
    return [e for e in extras if not e.get("systems") or d in e["systems"]]


def plugin_extras() -> list[dict]:
    """Each plugin of data/plugins.toml as an extra, off by default: its build
    dependencies go into the main install, then `shell-hub plugin build <id>`
    runs as you (`after`, "{cli}" = shell-hub). It stays off until it's
    switched on in the settings center (Global page)."""
    from . import plugins
    out = []
    for p in plugins.specs():
        tools = ", ".join(d.get("title", d["name"]) for d in p.get("download", []))
        out.append({
            "id": f"plugin-{p['id']}",
            "title": f"{p['title']}: {p.get('card', 'Hyprland plugin').lower()}",
            "subtitle": (f"Builds the {p['title']} Hyprland plugin by {p.get('by', '?')} ({p.get('license', '?')}) "
                         "on this PC: a few minutes" + (f", plus its build tools ({tools})" if tools else "") +
                         ". Turn it on in the settings center, Global page."),
            "default": False,
            "dnf": list(p.get("dnf", [])),
            "copr": [dict(c) for c in p.get("copr", [])],
            "after": [["{cli}", "plugin", "build", p["id"]]],
        })
    return out


@dataclass
class Policy:
    """What the installer may do beyond the recipes' wishes (see the policy
    half of data/installer_extras.toml). The empty Policy enables no COPR."""
    coprs: dict[str, list[str]] = field(default_factory=dict)   # repo -> includepkgs
    quickshell_repo: str = ""
    rename: dict[str, list[str]] = field(default_factory=dict)
    skip: dict[str, str] = field(default_factory=dict)          # package -> reason
    keep: list[str] = field(default_factory=list)               # never uninstalled (globs)


def load_policy(path: Path | None = None) -> Policy:
    d = _load_toml(path)
    pk = d.get("packages", {})
    return Policy(coprs={c["repo"]: list(c.get("includepkgs", [])) for c in d.get("copr", [])},
                  quickshell_repo=d.get("quickshell", {}).get("git_repo", ""),
                  rename={k: list(v) for k, v in pk.get("rename", {}).items()},
                  skip=dict(pk.get("skip", {})),
                  keep=list(d.get("uninstall", {}).get("keep", [])))


def _match(name: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def keep_for(d_name: str, keep: list[str]) -> list[str]:
    """The uninstall keep list for a distribution: Fedora's as it is, Arch's
    translated through data/arch_packages.toml (plus Arch's own core list)."""
    if d_name == distro.ARCH:
        return arch.load().keep_for_uninstall(keep)
    return list(keep)


def kept_packages(packages: list[str], keep: list[str], d_name: str) -> list[str]:
    """The recorded packages an uninstall would keep on this distribution."""
    if d_name == distro.ARCH:
        amap = arch.load()
        translated = amap.keep_for_uninstall(keep)
        return sorted(p for p in packages if amap.match_keep(p, translated))
    return sorted(p for p in packages if _match(p, keep))


# What may reach a root command line as one argument. Recipes, the extras file
# and installed.json are data: a "package" like `--setopt=gpgcheck=0`,
# `https://x/y.rpm` or `/tmp/z.rpm` would be an option or a file to dnf.
_PKG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._+-]*$")
_COPR_RE = re.compile(r"^@?[A-Za-z0-9_][A-Za-z0-9_.-]*/[A-Za-z0-9_][A-Za-z0-9_.+-]*$")
_FLATPAK_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)+$")
_REPO_ID_RE = re.compile(r"^[A-Za-z0-9_@][A-Za-z0-9_.:@+-]*$")
_PATTERN_RE = re.compile(r"^[A-Za-z0-9_*?\[][A-Za-z0-9._+*?\[\]-]*$")


def valid_package(name) -> bool:
    return isinstance(name, str) and bool(_PKG_RE.match(name))


def valid_copr(repo) -> bool:
    return isinstance(repo, str) and bool(_COPR_RE.match(repo))


def valid_flatpak(app) -> bool:
    return isinstance(app, str) and bool(_FLATPAK_RE.match(app))


def limit_for(patterns: list[str], have, need=()) -> list[str]:
    """includepkgs for a COPR shell-hub enables: its policy patterns minus the
    ones matching a package you already have (from Fedora or another repo: the
    new COPR must not replace it on the next `dnf upgrade`), plus the needed
    names a dropped pattern covered."""
    have = set(have)
    keep = [p for p in patterns if not any(fnmatch.fnmatchcase(i, p) for i in have)]
    return keep + sorted(n for n in set(need) if not _match(n, keep))


def _one_line(text: str) -> str:
    """Text for a `#` comment in a script: a newline would end the comment
    and make the rest a command."""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(text))


class _ExtraRecipe:
    """Lets an extra's dnf/copr lists go through deps.collect_from."""
    def __init__(self, extra: dict):
        self.data = {"deps": {"dnf": extra.get("dnf", []), "copr": extra.get("copr", []),
                              "flatpak": extra.get("flatpak", [])}}


# ---------------------------------------------------------------- plan

@dataclass
class Step:
    id: str
    title: str
    argv: list[str] | None          # None: nothing to run (manual / note)
    privileged: bool = False
    detail: str = ""
    kind: str = ""                  # extra | copr | quickshell | dnf | aur | local | flatpak | gpu | stage | setup | remove | manual
    summary: str = ""               # short form for logs when argv is a long script

    @property
    def command(self) -> str:
        if self.argv is None:
            return f"# {self.title}: {self.detail}"
        return shlex.join(self.argv)

    @property
    def shown(self) -> str:
        return self.summary or self.command


@dataclass
class Plan:
    steps: list[Step]
    deps: dict
    profiles: list[str]
    packages: list[str]             # every dnf package the main install asks for (or removes)
    coprs: list[str]                # COPRs it enables that were not there before (or removes)
    flatpaks: list[str] = field(default_factory=list)
    excludes: list[str] = field(default_factory=list)      # --exclude of the main install
    left_out: dict[str, str] = field(default_factory=dict)  # package -> why it is not asked for
    renamed: dict[str, list[str]] = field(default_factory=dict)
    ignored_coprs: list[tuple[str, str]] = field(default_factory=list)   # (repo, why)
    quickshell: dict = field(default_factory=dict)          # {"action": swap|install, "from_repo", "had_repo"}
    swaps: list[dict] = field(default_factory=list)         # uninstall: swaps undone
    kept: list[str] = field(default_factory=list)           # uninstall: recorded but never removed
    new_profiles: list[str] = field(default_factory=list)   # staged now, not in the store before
    files: dict[str, str] = field(default_factory=dict)     # written next to the root script
    distro: str = ""                                        # fedora | arch | unknown
    aur: list[str] = field(default_factory=list)            # Arch AUR packages to install

    @property
    def privileged(self) -> list[Step]:
        return [s for s in self.steps if s.privileged]

    @property
    def user(self) -> list[Step]:
        return [s for s in self.steps if not s.privileged]


def _expand(argv: list[str], home: Path) -> list[str]:
    return [str(home) + a[1:] if a == "~" or a.startswith("~/") else a for a in argv]


def copr_repo_id(repo: str) -> str:
    """dnf5's repo id for `dnf copr enable owner/project` (@group -> group_)."""
    owner, _, project = repo.partition("/")
    if owner.startswith("@"):
        owner = "group_" + owner[1:]
    return f"copr:copr.fedorainfracloud.org:{owner}:{project}"


def copr_repo_file(repo: str) -> str:
    return "/etc/yum.repos.d/_" + copr_repo_id(repo) + ".repo"


def _repo_overrides(overrides_dir: Path) -> dict[str, dict[str, str]]:
    """repo id -> {option: value} from dnf5's repos.override.d (what
    `dnf config-manager setopt <id>.enabled=0` writes)."""
    out: dict[str, dict[str, str]] = {}
    try:
        files = sorted(overrides_dir.glob("*.repo"))
    except OSError:
        return out
    for f in files:
        sect = None
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                sect = line[1:-1].strip()
            elif sect and "=" in line and not line.startswith(("#", ";")):
                k, _, v = line.partition("=")
                out.setdefault(sect, {})[k.strip()] = v.strip()
    return out


def copr_states(repos_dir: Path = Path("/etc/yum.repos.d"),
                overrides_dir: Path = Path("/etc/dnf/repos.override.d")) -> dict[str, bool]:
    """owner/project -> enabled, for every COPR repo file present (read-only).
    An `enabled` override set with dnf config-manager counts too."""
    out = {}
    overrides = _repo_overrides(overrides_dir)
    for f in repos_dir.glob("_copr:copr.fedorainfracloud.org:*.repo"):
        parts = f.stem.split(":")
        if len(parts) < 4:
            continue
        owner = parts[2]
        owner = "@" + owner[6:] if owner.startswith("group_") else owner
        enabled = True
        try:
            sect = None
            for line in f.read_text(errors="replace").splitlines():
                line = line.strip()
                if line.startswith("["):
                    sect = line.strip("[]")
                elif sect and sect.startswith("copr:") and line.replace(" ", "").lower() in ("enabled=0", "enabled=false"):
                    enabled = False
        except OSError:
            pass
        ov = overrides.get(f.stem[1:], {}).get("enabled", "").lower()
        if ov in ("0", "false", "no"):
            enabled = False
        elif ov in ("1", "true", "yes"):
            enabled = True
        out[f"{owner}/{':'.join(parts[3:])}"] = enabled
    return out


def enabled_coprs(repos_dir: Path = Path("/etc/yum.repos.d"),
                  overrides_dir: Path = Path("/etc/dnf/repos.override.d")) -> set[str]:
    return {r for r, on in copr_states(repos_dir, overrides_dir).items() if on}


def installed_flatpaks() -> set[str]:
    """App ids installed for the user or system-wide (read-only)."""
    try:
        out = subprocess.run(["flatpak", "list", "--app", "--columns=application"],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {l.strip() for l in out.splitlines() if l.strip() and l.strip() != "Application ID"}


def installed_from_repo(name: str) -> str:
    """The repo id an installed package came from ('' if unknown). Read-only;
    no repo is loaded, so it is quick and writes no metadata cache. Arch has
    no COPRs, so this is only used on Fedora."""
    if distro.current() == distro.ARCH:
        return ""
    try:
        out = subprocess.run(["dnf", "-q", "--disablerepo=*", "repoquery", "--installed",
                              "--qf", "%{from_repo}\n", name],
                             capture_output=True, text=True, timeout=60).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return ""
    return out[0] if out else ""


def _clean(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "build"


_PRIV_WORDS = re.compile(r"(^|[\s;&|(`])(sudo|pkexec|doas|su)(\s|$)")


def local_build_argv(entry: dict, home: Path, cache: Path) -> list[str] | None:
    """One user-level command for a [deps].local entry, installing to ~/.local.
    Every form is safe to run again. None: not automatic (shown as manual)."""
    name, method, url = entry.get("name", ""), entry.get("method", ""), entry.get("url", "")
    local = home / ".local"
    q = shlex.quote
    if entry.get("cmd"):
        if _PRIV_WORDS.search(entry["cmd"]):
            return None                 # never escalate from a user step
        d = cache / "build" / _clean(name)
        return ["bash", "-c", f"set -e; mkdir -p {q(str(d))}; cd {q(str(d))}; {entry['cmd']}"]
    if method == "pip":
        spec = f"git+{url}" if url.startswith(("http://", "https://")) and not url.endswith((".whl", ".tar.gz")) else (url or name)
        return ["python3", "-m", "pip", "install", "--user", "--upgrade", spec]
    if method == "cargo":
        src = ["--git", url] if url else [name]
        return ["cargo", "install", "--locked", "--root", str(local)] + src
    if method == "go":
        pkg = re.sub(r"^https?://", "", url or name).removesuffix(".git")
        if "@" not in pkg:
            pkg += "@latest"
        return ["env", f"GOBIN={local / 'bin'}", "go", "install", pkg]
    if method == "npm":
        return ["npm", "install", "-g", "--prefix", str(local), url or name]
    if method in ("cmake", "meson"):
        if not url:
            return None
        d = cache / "build" / _clean(name)
        fetch = (f"mkdir -p {q(str(d.parent))}; if [ -d {q(str(d))}/.git ]; then git -C {q(str(d))} pull --ff-only; "
                 f"else git clone --depth 1 -- {q(url)} {q(str(d))}; fi")
        if method == "cmake":
            build = (f"cmake -S {q(str(d))} -B {q(str(d))}/build -DCMAKE_BUILD_TYPE=Release "
                     f"-DCMAKE_INSTALL_PREFIX={q(str(local))} && cmake --build {q(str(d))}/build --parallel \"$(nproc)\" && "
                     f"cmake --install {q(str(d))}/build")
        else:
            build = (f"meson setup --reconfigure --prefix={q(str(local))} {q(str(d))}/build {q(str(d))} && "
                     f"meson install -C {q(str(d))}/build")
        return ["bash", "-c", f"set -e; {fetch}; {build}"]
    return None


def system_addon(r: Recipe) -> bool:
    return r.group == "addon" and bool(r.get("addon", "system", default=False))


def stageable(r: Recipe) -> bool:
    """Gets a profile in the store: has an upstream and something to copy.

    A shell that ships as a system package (Caelestia, Noctalia) has no files
    to copy, but its [hypr] base still gets the generic layer and binds; it
    must be staged too, or the installer would install it without ever
    offering a switch.
    """
    if r.data.get("adopt") or not r.data.get("upstream") or system_addon(r):
        return False
    return (bool(r.files) or r.hypr.get("format", "none") != "none"
            or bool(r.hypr.get("base")))


# Root half of a COPR step: enable, limit with includepkgs, and limit (or
# disable) the runtime-dependency repos (coprdep:...) `dnf copr enable` adds to
# the same file. If limiting fails the COPR is removed again, so it never
# stays enabled unlimited. `dnf copr enable` writes coprdep repos with
# gpgcheck=0: one that stays on (another COPR on the list) gets gpgcheck=1 and
# that COPR's own signing key; any other (not on the list, or not hosted on
# copr.fedorainfracloud.org) is turned off.
# Args: repo file repo_id includepkgs [owner/proj=pkgs ...]
COPR_ENABLE_SH = r"""set -uf
repo=$1 file=$2 id=$3 pkgs=$4; shift 4
fail() { echo "shell-hub: $1; removing $repo again"; dnf copr remove -y "$repo"; exit 1; }
copr_url=https://download.copr.fedorainfracloud.org/results/
dnf copr enable -y "$repo" || exit 1
dnf config-manager setopt "$id.includepkgs=$pkgs" || fail "could not limit $id"
[ -f "$file" ] || fail "$file was not written"
for dep in $(sed -n 's/^\[\(coprdep:[^]]*\)\]$/\1/p' "$file"); do
  url=$(awk -v s="[$dep]" '$0 == s {f = 1; next} /^\[/ {f = 0} f && /^baseurl=/ {print substr($0, 9); exit}' "$file")
  dp=
  case $url in
    "$copr_url"*) dp=$(printf '%s\n' "${url#"$copr_url"}" | sed -n 's#^\([^/][^/]*\)/\([^/][^/]*\)/.*#\1/\2#p') ;;
  esac
  lim=
  if [ -n "$dp" ]; then
    for m in "$@"; do [ "${m%%=*}" = "$dp" ] && lim=${m#*=}; done
  fi
  if [ -n "$lim" ]; then
    dnf config-manager setopt "$dep.includepkgs=$lim" "$dep.gpgcheck=1" "$dep.gpgkey=$copr_url$dp/pubkey.gpg" \
      || fail "could not limit $dep"
    echo "runtime dependency $dep limited to $lim (signature checked with $dp's key)"
  else
    dnf config-manager setopt "$dep.enabled=0" || fail "could not disable $dep"
    echo "runtime dependency $dep (${dp:-$url}) disabled: not on shell-hub's COPR list"
  fi
done
"""

# Uninstall: refuse to run `dnf remove` without its protected-packages list.
# Args: list-file dnf-argv...
PROTECTED_RM_SH = r"""set -u
f=$1; shift
[ -s "$f" ] || { echo "shell-hub: $f is missing; not removing anything"; exit 1; }
exec "$@"
"""

# Arch: quickshell and quickshell-git conflict, so a swap is a removal
# followed by the install. `pacman -R` refuses because another package (on
# Omarchy, `omarchy`) depends on quickshell; -Rdd skips that check because the
# replacement provides the old name. If the install fails, the old package is
# put back so the desktop is never left without it. The step may run as root
# (repo package) or as you (AUR through yay), so escalate only when needed.
# Args: old-package install-argv...
PACMAN_SWAP_SH = r"""set -u
old=$1; shift
asroot() { if [ "$(id -u)" -eq 0 ]; then "$@"; else sudo -- "$@"; fi; }
if asroot pacman -Q -- "$old" >/dev/null 2>&1; then
  echo "shell-hub: removing $old (the replacement provides it)"
  asroot pacman -Rdd --noconfirm -- "$old" || exit 1
  "$@"
  rc=$?
  if [ "$rc" -eq 0 ]; then exit 0; fi
  echo "shell-hub: installing the replacement failed; putting $old back" >&2
  asroot pacman -S --needed --noconfirm -- "$old" || true
  exit "$rc"
fi
exec "$@"
"""

# Arch: one name that cannot be built must not sink the other AUR packages
# (they are built in one transaction). If that transaction fails, each package
# is tried on its own and the ones that still fail are named. Args: helper packages...
AUR_INSTALL_SH = r"""set -u
helper=$1; shift
if [ $# -eq 0 ]; then exit 0; fi
if "$helper" -S --needed --noconfirm --sudoloop -- "$@"; then exit 0; fi
echo "shell-hub: the combined AUR transaction failed; retrying one package at a time" >&2
failed=()
for p in "$@"; do
  if "$helper" -S --needed --noconfirm --sudoloop -- "$p"; then
    echo "shell-hub: $p installed"
  else
    echo "shell-hub: $p failed" >&2
    failed+=("$p")
  fi
done
if [ ${#failed[@]} -gt 0 ]; then
  echo "shell-hub: these AUR packages failed to install: ${failed[*]}" >&2
  exit 1
fi
"""

# Arch: one unknown name makes pacman refuse the whole transaction, so a
# package that is no longer in the repos is skipped (and reported) instead.
# Args: packages...
PACMAN_INSTALL_SH = r"""set -u
pkgs=()
for p in "$@"; do
  if pacman -Si -- "$p" >/dev/null 2>&1; then
    pkgs+=("$p")
  else
    echo "shell-hub: $p is not in the Arch repos, skipped" >&2
  fi
done
if [ ${#pkgs[@]} -gt 0 ]; then exec pacman -S --needed --noconfirm -- "${pkgs[@]}"; fi
exit 0
"""

# Uninstall half: drop the overrides set above, then the repo file. Args: repo file
COPR_REMOVE_SH = r"""set -uf
repo=$1 file=$2
if [ ! -f "$file" ]; then echo "$repo is already gone"; exit 0; fi
for id in $(sed -n 's/^\[\(copr[^]]*\)\]$/\1/p' "$file"); do
  for opt in includepkgs enabled gpgcheck gpgkey; do
    dnf config-manager unsetopt "$id.$opt" >/dev/null 2>&1 || true
  done
done
dnf copr remove -y "$repo"
"""


def build_plan(recipes: list[Recipe], extras: list[dict], *, have: set[str] = frozenset(),
               copr_enabled: set[str] = frozenset(), copr_present: set[str] | None = None,
               have_flatpaks: set[str] = frozenset(), have_profiles: set[str] = frozenset(),
               policy: Policy | None = None, qs_from_repo: str = "", home: Path | None = None,
               cache: Path | None = None, project: Path | None = None, run_setup: bool = True,
               gpu: str = "", distro_name: str | None = None,
               aur_helper: str | None = None) -> Plan:
    """`have`: installed package names; `copr_enabled`/`copr_present`: COPRs
    enabled / with a repo file; `have_flatpaks`, `have_profiles`: already
    there (not recorded as the installer's); `qs_from_repo`: where stable
    quickshell came from (kept for --uninstall's swap back); `gpu`: the graphics
    card chosen on the add-ons page (data/gpu_env.toml), saved before staging
    so every profile gets the other vendors' variables turned off.

    `distro_name` defaults to the running system. On Arch, recipe packages are
    translated (data/arch_packages.toml), COPRs do not exist, and AUR packages
    are installed as the user through yay/paru when one is installed."""
    d_name = distro_name or distro.current()
    helper = distro.aur_helper() if aur_helper is None else aur_helper
    extras = extras_for(extras, d_name)
    policy = policy if policy is not None else load_policy()
    home = home or paths.HOME
    cache = cache or paths.CACHE.parent
    cli = str((project or paths.PROJECT) / "bin" / "shell-hub")
    present = set(copr_enabled) | set(copr_present or ())
    srcs = list(recipes) + [_ExtraRecipe(e) for e in extras]
    d = deps.collect_from(srcs, have, distro_name=d_name)
    amap = arch.load() if d_name == distro.ARCH else None
    steps: list[Step] = []

    # ---- which packages
    renamed: dict[str, list[str]] = {}
    aur_named: set[str] = set()
    if amap is not None:
        renamed = dict(d.get("renamed", {}))
        named = set(d["named"])
        left_out = dict(d.get("skipped", {}))
        aur_named = set(d.get("aur", []))
    else:
        named = set()
        for n in d["named"]:
            if n in policy.rename:
                renamed[n] = policy.rename[n]
                named.update(policy.rename[n])
            else:
                named.add(n)
        left_out = {n: policy.skip[n] for n in sorted(named) if n in policy.skip}
    left_out.update({n: "not a valid package name: refused" for n in sorted(named) if not valid_package(n)})
    named -= set(left_out)
    want = {n for n in named if n not in have}

    # quickshell and quickshell-git both ship /usr/bin/qs: never ask for both,
    # and switch to -git (when a shell needs it) in a transaction of its own
    qs: dict = {}
    excludes: list[str] = []
    qs_id = copr_repo_id(policy.quickshell_repo) if policy.quickshell_repo and d_name != distro.ARCH else ""
    if QSG in named:
        want -= {QS, QSG}
        excludes = [QS, QSG]
        if QSG not in have:
            qs = {"action": "swap" if QS in have else "install", "had_repo": qs_from_repo if QS in have else ""}
    elif QSG in have:
        want.discard(QS)
        excludes = [QS]
    else:
        excludes = [QSG]

    # ---- 1. user-level extras that must run first (snapshot, flathub remote)
    for e in extras:
        for i, argv in enumerate(e.get("user", [])):
            steps.append(Step(f"extra:{e['id']}:{i}", e.get("title", e["id"]), _expand(argv, home),
                              detail=e.get("subtitle", ""), kind="extra"))

    # ---- 2. privileged: one pkexec script
    for e in extras:
        for i, argv in enumerate(e.get("root", [])):
            steps.append(Step(f"root:{e['id']}:{i}", e.get("title", e["id"]), list(argv),
                              privileged=True, detail=e.get("subtitle", ""), kind="extra"))
    new_coprs: list[str] = []
    ignored: list[tuple[str, str]] = []
    if d_name != distro.ARCH:
        policy_coprs = {}
        for repo, pats in policy.coprs.items():
            if not valid_copr(repo) or not all(isinstance(p, str) and _PATTERN_RE.match(p) for p in pats):
                ignored.append((repo, "not a valid COPR name or package list in the policy: refused"))
            else:
                policy_coprs[repo] = pats
        # coprdep repos: the same limits, minus what you already have
        copr_args = [f"{r}={','.join(limit_for(p, have))}" for r, p in policy_coprs.items() if p]
        needs = want | ({QSG} if qs else set())
        for repo, pats in policy_coprs.items():
            if repo in copr_enabled or not pats:
                continue
            hit = sorted(p for p in needs if _match(p, pats))
            if not hit:
                continue
            if repo in present:
                ignored.append((repo, "you have it but it is disabled: enable it yourself to use it"))
                continue
            lim = limit_for(pats, have, hit)
            new_coprs.append(repo)
            steps.append(Step(f"copr:{repo}", f"Enable COPR {repo}",
                              ["bash", "-c", COPR_ENABLE_SH, "shellhub-copr", repo, copr_repo_file(repo),
                               copr_repo_id(repo), ",".join(lim)] + copr_args,
                              privileged=True, kind="copr",
                              detail=f"for {', '.join(hit)}; limited to {', '.join(lim)}"
                                     + (" (not the packages you already have)" if lim != list(pats) else ""),
                              summary=(f"dnf copr enable -y {repo} && dnf config-manager setopt "
                                       f"{copr_repo_id(repo)}.includepkgs={','.join(lim)} "
                                       "(and its coprdep repos limited the same way with gpgcheck on, "
                                       "or disabled)")))
        for repo in d["copr_all"]:
            if repo in copr_enabled or repo in new_coprs or repo in policy.coprs:
                continue
            ignored.append((repo, "not on shell-hub's COPR list: its packages come from your other repos if they have them"))

    qs_step: Step | None = None
    if qs:
        if d_name == distro.ARCH:
            qs_aur = bool(amap and amap.is_aur(QSG))
            if qs_aur and not helper:
                left_out[QSG] = "AUR package: install yay or paru (or build it by hand)"
                qs = {}
            else:
                if qs["action"] == "swap":
                    title, detail = ("Swap quickshell for quickshell-git",
                                     "a chosen shell needs quickshell-git; both ship /usr/bin/qs. "
                                     "Undo: shell-hub install --uninstall, or sudo pacman -S quickshell")
                else:
                    title, detail = "Install quickshell-git", "after the packages it builds against"
                if qs_aur:
                    argv = [helper, "-S", "--needed", "--noconfirm", "--sudoloop", QSG]
                    aur_named.add(QSG)
                else:
                    argv = ["pacman", "-S", "--needed", "--noconfirm", QSG]
                if qs["action"] == "swap":
                    argv = ["bash", "-c", PACMAN_SWAP_SH, "shellhub-swap", QS, *argv]
                qs_step = Step("quickshell-git", title, argv,
                               privileged=not qs_aur, detail=detail, kind="quickshell")
        else:
            from_repo = []
            if policy.quickshell_repo and (policy.quickshell_repo in copr_enabled or policy.quickshell_repo in new_coprs):
                from_repo = [f"--from-repo={qs_id}"]
                qs["from_repo"] = qs_id
            if qs["action"] == "swap":
                argv = ["dnf", "swap", "-y"] + from_repo + [QS, QSG]
                title, detail = ("Swap quickshell for quickshell-git",
                                 "a chosen shell needs quickshell-git; both ship /usr/bin/qs. "
                                 "Undo: shell-hub install --uninstall, or sudo dnf swap quickshell-git quickshell")
            else:
                argv = ["dnf", "install", "-y"] + from_repo + [QSG]
                title, detail = "Install quickshell-git", "after the packages it builds against"
            qs_step = Step("quickshell-git", title, argv, privileged=True, detail=detail, kind="quickshell")

    packages = sorted(want)
    aur_packages = sorted(p for p in packages if p in aur_named)
    if amap is not None:
        # An AUR package that provides a repo package (swaylock-effects ships
        # swaylock, qt6ct-kde ships qt6ct) makes pacman refuse a transaction
        # that installs both. The AUR one wins; the repo one is not asked for.
        replaced = amap.replaced_repo_packages(aur_packages)
        if replaced:
            want -= set(replaced)
            left_out.update({p: f"replaced by {a}" for p, a in sorted(replaced.items())})
            packages = sorted(want)
            aur_packages = sorted(p for p in packages if p in aur_named)
    repo_packages = sorted(p for p in packages if p not in aur_named)
    if repo_packages:
        if d_name == distro.ARCH:
            steps.append(Step("dnf", f"Install {len(repo_packages)} packages",
                              ["bash", "-c", PACMAN_INSTALL_SH, "shellhub-pacman", *repo_packages],
                              privileged=True, detail=" ".join(repo_packages), kind="dnf",
                              summary="pacman -S --needed --noconfirm " + shlex.join(repo_packages)))
        else:
            steps.append(Step("dnf", f"Install {len(packages)} packages",
                              ["dnf", "install", "-y", "--skip-unavailable", "--skip-broken"]
                              + [f"--exclude={x}" for x in excludes] + packages,
                              privileged=True, detail=" ".join(packages), kind="dnf"))
    if qs_step is not None:
        # After the packages: quickshell-git's build dependencies (cmake,
        # qt6-shadertools, cli11 ...) came in with the main install, and the
        # AUR step below needs it in place for caelestia-shell's dependency.
        steps.append(qs_step)
    if aur_packages:
        if helper:
            steps.append(Step("aur", f"Install {len(aur_packages)} AUR packages",
                              ["bash", "-c", AUR_INSTALL_SH, "shellhub-aur", helper, *aur_packages],
                              detail=", ".join(aur_packages), kind="aur",
                              summary=f"{helper} -S --needed --noconfirm --sudoloop {shlex.join(aur_packages)}"))
        else:
            left_out.update({p: "AUR package: install yay or paru (or build it by hand)"
                             for p in aur_packages if p not in left_out})

    # ---- 3. ~/.local builds (as the user)
    for l in d["local"]:
        argv = local_build_argv(l, home, cache)
        steps.append(Step(f"local:{l['name']}", f"Build {l['name']} ({l.get('method', '?')})", argv,
                          detail=l.get("notes", "") if argv else
                          f"not automatic: {l.get('method', '')} {l.get('url', '')}".strip(),
                          kind="local"))

    # ---- 3b. extras that need the packages first (Hyprland plugin builds)
    for e in extras:
        for i, argv in enumerate(e.get("after", [])):
            steps.append(Step(f"after:{e['id']}:{i}", e.get("title", e["id"]),
                              [cli if a == "{cli}" else a for a in _expand(argv, home)],
                              detail=e.get("subtitle", ""), kind="extra"))

    # ---- 4. flatpaks (user); ones you already have (user or system) are left alone
    left_out.update({f: "not a valid Flatpak app id: refused" for f in d["flatpak"] if not valid_flatpak(f)})
    flatpaks = [f for f in d["flatpak"] if f not in have_flatpaks and valid_flatpak(f)]
    if flatpaks and not any(s.argv and "remote-add" in s.argv and "flathub" in s.argv for s in steps):
        steps.append(Step("flathub-remote", "Add Flathub for your user",
                          ["flatpak", "remote-add", "--user", "--if-not-exists", "flathub", FLATHUB_URL],
                          kind="flatpak"))
    for f in flatpaks:
        steps.append(Step(f"flatpak:{f}", f"Flatpak {f}",
                          ["flatpak", "install", "-y", "--user", "--noninteractive", "flathub", f],
                          kind="flatpak"))

    # ---- 5a. graphics card: saved first, so staging turns the other vendors'
    # variables off; the step also covers profiles already in the store
    if gpu:
        from . import gpu as gpu_mod
        label = gpu_mod.vendors().get(gpu, {}).get("label", gpu)
        steps.append(Step("gpu", f"Graphics card: {label}", [cli, "gpu", gpu],
                          detail="turns off the environment variables shells set for other graphics cards",
                          kind="gpu"))
    # ---- 5. profiles into the store
    profiles = []
    for r in recipes:
        if stageable(r):
            profiles.append(r.id)
            steps.append(Step(f"stage:{r.id}", f"Stage {r.name}", [cli, "stage", r.id],
                              detail=r.data.get("upstream", ""), kind="stage"))
        elif system_addon(r):
            steps.append(Step(f"manual:{r.id}", f"{r.name} (system-wide add-on)", None,
                              detail=r.get("app", "install", default="") or "install it by hand",
                              kind="manual"))
    # ---- 6. common layer, ~/.local/bin/shell-hub, session tweaks (as the user)
    if run_setup:
        steps.append(Step("setup", "Set up shell-hub", [cli, "setup"],
                          detail="common Hyprland layer, the shell-hub command, session tweaks", kind="setup"))
    return Plan(steps, d, profiles, packages, new_coprs, flatpaks=flatpaks, excludes=excludes,
                left_out=left_out, renamed=renamed, ignored_coprs=ignored, quickshell=qs,
                new_profiles=[r for r in profiles if r not in have_profiles],
                distro=d_name, aur=aur_packages if helper else [])


def missing_after(plan: Plan, after: set[str]) -> list[str]:
    """Packages the plan asked for that are not installed afterwards (dnf's
    --skip-unavailable / --skip-broken skip them without failing)."""
    out = [p for p in plan.packages if p not in after]
    if plan.quickshell and QSG not in after:
        out.append(QSG)
    return sorted(out)


# ---------------------------------------------------------------- scripts

ROOT_HEADER = """#!/usr/bin/env bash
# shell-hub installer: the only part that runs as root (through pkexec).
# It writes nothing in your home folder. Each step is safe to run again.
# A failed step does not stop the others (the main install still runs
# without what that step would have added).
set -u
export LC_ALL=C PATH=/usr/sbin:/usr/bin
umask 022
CANCEL={cancel}
failed=0
step() {{
  local id=$1 shown=$2; shift 2
  if [ -e "$CANCEL" ]; then echo "{mark} $id skip"; return; fi
  echo "{mark} $id start"
  echo "+ $shown"
  "$@" </dev/null 2>&1
  local rc=$?
  if [ $rc -eq 0 ]; then echo "{mark} $id ok"; else echo "{mark} $id fail $rc"; failed=$((failed+1)); fi
}}
"""


def render_root_script(plan: Plan, cancel_file: str = "/nonexistent") -> str:
    lines = [ROOT_HEADER.format(cancel=shlex.quote(cancel_file), mark=STEP_MARK)]
    for s in plan.privileged:
        if s.argv is None:
            continue
        lines.append(f"# {_one_line(s.title)}")
        lines.append(f"step {shlex.quote(s.id)} {shlex.quote(s.shown)} {shlex.join(s.argv)}")
    lines.append('echo "failed steps: $failed"')
    lines.append("exit 0")
    return "\n".join(lines) + "\n"


def parse_mark(line: str) -> tuple[str, str] | None:
    """'::shellhub-step copr:a/b ok' -> ('copr:a/b', 'ok'). The mark may follow
    output that did not end in a newline; see split_mark."""
    m = split_mark(line)
    return m[1] if m else None


def split_mark(line: str) -> tuple[str, tuple[str, str]] | None:
    """(text before the mark, (step id, state)) or None."""
    i = line.find(STEP_MARK + " ")
    if i < 0:
        return None
    parts = line[i + len(STEP_MARK) + 1:].split()
    if len(parts) < 2:
        return None
    return line[:i], (parts[0], parts[1])


def commands_text(plan: Plan) -> str:
    """The plan as commands to paste into a terminal (sudo for the root part)."""
    out = ["# shell-hub install plan", ""]
    for s in plan.steps:
        if s.argv is None:
            out.append(_one_line(f"# manual: {s.title}: {s.detail}"))
        else:
            out.append(("sudo " if s.privileged else "") + shlex.join(s.argv))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- record

RECORD_KEYS = ("packages", "dependencies", "coprs", "flatpaks", "local", "profiles")


def merge_record(old: dict, plan: Plan, before: set[str], after: set[str],
                 done: set[str], when: str | None = None) -> dict:
    """installed.json after an install. Only what was not there before and is
    there now counts as added by shell-hub; `dependencies` are the other new
    packages dnf pulled in (never removed by name, only kept unprotected)."""
    rec = {k: list(old.get(k, [])) for k in RECORD_KEYS}
    swaps = [dict(s) for s in old.get("swaps", [])]
    # no package list from before the install (rpm could not be read): nothing
    # can be told apart from what you had, so no package is recorded as added
    # (--uninstall would otherwise remove packages you installed yourself)
    measured = bool(before) and bool(after)
    added = sorted(p for p in plan.packages if p not in before and p in after) if measured else []
    swapped = False
    if measured and plan.quickshell and "quickshell-git" in done and QSG not in before and QSG in after:
        if plan.quickshell["action"] == "swap":
            swapped = True
            if not any(s.get("to") == QSG for s in swaps):
                swaps.append({"from": QS, "to": QSG, "from_repo": plan.quickshell.get("had_repo", "")})
        else:
            added.append(QSG)
    pulled: set[str] = set()
    if measured:                        # both measured (the privileged part ran)
        pulled = set(after) - set(before) - set(added) - ({QSG} if swapped else set())
    rec["packages"] = sorted(set(rec["packages"]) | set(added))
    rec["dependencies"] = sorted((set(rec["dependencies"]) | pulled) - set(rec["packages"]))
    rec["coprs"] = sorted(set(rec["coprs"]) | {c for c in plan.coprs if f"copr:{c}" in done})
    rec["flatpaks"] = sorted(set(rec["flatpaks"]) |
                             {s.id.split(":", 1)[1] for s in plan.steps if s.kind == "flatpak"
                              and s.id.startswith("flatpak:") and s.id in done})
    rec["local"] = sorted(set(rec["local"]) |
                          {s.id.split(":", 1)[1] for s in plan.steps if s.kind == "local" and s.id in done})
    rec["profiles"] = sorted(set(rec["profiles"]) | {p for p in plan.new_profiles if f"stage:{p}" in done})
    rec["swaps"] = swaps
    hist = list(old.get("history", []))
    hist.append({"time": when or time.strftime("%Y-%m-%d %H:%M:%S"), "added": sorted(added),
                 "swapped": swapped,
                 "profiles": [p for p in plan.profiles if f"stage:{p}" in done]})
    rec["history"] = hist[-20:]
    return rec


# ---------------------------------------------------------------- uninstall

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def store_profiles(store: Path | None = None, active: str | None = None,
                   only: set[str] | None = None, busy: set[str] = frozenset()) -> list[tuple[str, bool, str]]:
    """(id, removable, note) for each profile in the store. `only`: the ones
    the installer recorded (others are not offered: the installer did not put
    them there). The active one, and add-ons it uses, can't be removed (its
    symlinks point into them); BASE is never listed."""
    store = store or paths.STORE
    out = []
    if not store.is_dir():
        return out
    for d in sorted(store.iterdir()):
        if not d.is_dir() or d.name.startswith(".") or not _SAFE_ID.match(d.name):
            continue
        if only is not None and d.name not in only:
            continue
        if d.name == active:
            out.append((d.name, False, "active: switch to another profile first"))
        elif d.name in busy:
            out.append((d.name, False, "an add-on enabled for a profile: disable it first"))
        else:
            out.append((d.name, True, ""))
    return out


def uninstall_plan(profiles: list[str], packages: list[str], coprs: list[str],
                   flatpaks: list[str], *, swaps: list[dict] = (), store: Path | None = None,
                   active: str | None = None, busy: set[str] = frozenset(),
                   installed: set[str] | None = None, ours: set[str] = frozenset(),
                   keep: list[str] = (), copr_enabled: set[str] = frozenset(),
                   workdir: Path | None = None, distro_name: str | None = None) -> Plan:
    """Removes only what the record says the installer added.

    packages: removed with dnf (or pacman -R on Arch), minus `keep` globs (core
    packages) and names no longer installed. On Fedora every other installed
    package (`installed` - `ours` - the removed ones, plus kept ones) goes into
    a protected_packages file in `workdir`, so dnf refuses (and changes
    nothing) rather than remove a package you had or installed later that
    depends on one of them. Arch's pacman refuses a removal that would break
    a dependency by itself.
    swaps: [{"from", "to", "from_repo"}] put back with dnf swap / pacman -S."""
    d_name = distro_name or distro.current()
    store = store or paths.STORE
    steps, files = [], {}
    # installed.json is a file in your home: nothing in it reaches a root
    # command line unless it looks like what the installer wrote there
    bad = ([f"package {p!r}" for p in packages if not valid_package(p)]
           + [f"COPR {c!r}" for c in coprs if not valid_copr(c)]
           + [f"Flatpak {f!r}" for f in flatpaks if not valid_flatpak(f)]
           + [f"swap {s!r}" for s in swaps if not isinstance(s, dict)
              or not valid_package(s.get("from")) or not valid_package(s.get("to"))])
    if bad:
        raise ValueError(f"refusing: {', '.join(bad)} in {installed_record_path().name} is not valid")
    for p in profiles:
        if not _SAFE_ID.match(p) or p == active or p in busy:
            raise ValueError(f"refusing to remove profile {p!r}")
        target = store / p
        if target.resolve().parent != store.resolve() or target.resolve() == paths.BASE.resolve():
            raise ValueError(f"refusing to remove {target}")
        steps.append(Step(f"remove:{p}", f"Remove profile {p}", ["rm", "-rf", "--", str(target)],
                          detail=str(target), kind="remove"))
    for f in flatpaks:
        steps.append(Step(f"flatpak-remove:{f}", f"Remove flatpak {f}",
                          ["flatpak", "uninstall", "-y", "--user", "--noninteractive", f], kind="flatpak"))
    if d_name == distro.ARCH:
        amap = arch.load()
        keep = amap.keep_for_uninstall(keep)
        kept = sorted(p for p in packages if amap.match_keep(p, keep))
    else:
        kept = sorted(p for p in packages if _match(p, keep))
    remove = sorted(p for p in set(packages) if not _match(p, keep) and (installed is None or p in installed))
    if remove:
        if d_name == distro.ARCH:
            rm = ["pacman", "-R", "--noconfirm", "--"] + remove
            steps.append(Step("dnf-remove", f"Remove {len(remove)} packages", rm, privileged=True,
                              detail=" ".join(remove), kind="dnf", summary=shlex.join(rm)))
        else:
            if installed is None or workdir is None:
                raise ValueError("removing packages needs the installed set and a work dir (protected list)")
            protect = (set(installed) - set(ours) - set(remove)) | {p for p in installed if _match(p, keep)}
            files["protected-packages.conf"] = "\n".join(sorted(protect)) + "\n"
            pf = Path(workdir) / "protected-packages.conf"
            rm = ["dnf", f"--setopt=protected_packages={DNF_PROTECTED_DEFAULT},glob:{pf}", "remove", "-y"] + remove
            # a glob that matches nothing would quietly drop the protection: check first
            steps.append(Step("dnf-remove", f"Remove {len(remove)} packages",
                              ["bash", "-c", PROTECTED_RM_SH, "shellhub-remove", str(pf)] + rm, privileged=True,
                              detail=" ".join(remove), kind="dnf", summary=shlex.join(rm)))
    for s in swaps:
        if d_name == distro.ARCH:
            steps.append(Step(f"swap-back:{s['to']}", f"Swap {s['to']} back to {s['from']}",
                              ["bash", "-c", PACMAN_SWAP_SH, "shellhub-swap", s["to"],
                               "pacman", "-S", "--needed", "--noconfirm", s["from"]],
                              privileged=True, kind="quickshell",
                              summary=f"pacman -R {shlex.join([s['to']])} && pacman -S {s['from']}"))
            continue
        fr = str(s.get("from_repo") or "")
        # an odd repo id is not passed on: dnf then picks the repo itself
        ok = _REPO_ID_RE.match(fr) and not fr.startswith("@") and (not fr.startswith("copr:") or any(
            copr_repo_id(c) == fr for c in copr_enabled))
        steps.append(Step(f"swap-back:{s['to']}", f"Swap {s['to']} back to {s['from']}",
                          ["dnf", "swap", "-y"] + ([f"--from-repo={fr}"] if ok else []) + [s["to"], s["from"]],
                          privileged=True, kind="quickshell"))
    for c in coprs:
        if d_name == distro.ARCH:
            continue
        steps.append(Step(f"copr-remove:{c}", f"Remove COPR {c}",
                          ["bash", "-c", COPR_REMOVE_SH, "shellhub-copr", c, copr_repo_file(c)],
                          privileged=True, kind="copr",
                          summary=f"dnf config-manager unsetopt (its includepkgs) && dnf copr remove -y {c}"))
    # user steps first, then the privileged ones together (one pkexec):
    # packages, then swaps (a removed package may need the -git build), then COPRs
    steps.sort(key=lambda s: s.privileged)
    return Plan(steps, {}, list(profiles), remove,
                list(coprs) if d_name != distro.ARCH else [],
                flatpaks=list(flatpaks), swaps=[dict(s) for s in swaps], kept=kept,
                files=files, distro=d_name)


def forget(old: dict, plan: Plan, done: set[str]) -> dict:
    """installed.json after an uninstall: drop what was removed."""
    rec = dict(old)
    rec["profiles"] = [p for p in old.get("profiles", []) if f"remove:{p}" not in done]
    if "dnf-remove" in done:
        rec["packages"] = [p for p in old.get("packages", []) if p not in plan.packages]
    rec["coprs"] = [c for c in old.get("coprs", []) if f"copr-remove:{c}" not in done]
    rec["flatpaks"] = [f for f in old.get("flatpaks", []) if f"flatpak-remove:{f}" not in done]
    rec["swaps"] = [s for s in old.get("swaps", []) if f"swap-back:{s.get('to')}" not in done]
    return rec


def installed_record_path() -> Path:
    return paths.ROOT / "installed.json"


def is_fedora(os_release: str) -> bool:
    return distro.identify(os_release) == distro.FEDORA


def is_arch(os_release: str) -> bool:
    return distro.identify(os_release) == distro.ARCH


def env_with_project(project: Path | None = None) -> dict:
    env = dict(os.environ)
    root = str(project or paths.PROJECT)
    env["PYTHONPATH"] = root + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # The GUI runs user steps without a terminal, so sudo (yay/paru installing
    # an AUR package) cannot read a password from one. A graphical askpass
    # dialog is used instead; a terminal run keeps sudo's own prompt.
    askpass = Path(root) / "tools" / "askpass.sh"
    if askpass.is_file():
        env.setdefault("SUDO_ASKPASS", str(askpass))
    return env
