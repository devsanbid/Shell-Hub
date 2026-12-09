"""Fetch a recipe's upstream repo and build its profile in the store.

    STORE/<id>/config/<path>   files that get symlinked to ~/.config/<path>
    STORE/<id>/home/<path>     files that get symlinked to ~/<path>
    STORE/<id>/manifest.json   commit, time, conversion report
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import paths
from .recipe import Recipe, RecipeError, check_owned


def target(owned: str) -> Path:
    """Where an owned path lives in the user's home."""
    check_owned(owned)
    if owned.startswith("~/"):
        return paths.HOME / owned[2:]
    return paths.CONFIG / owned


def store_path(rid: str, owned: str) -> Path:
    check_owned(owned)
    if owned.startswith("~/"):
        return paths.STORE / rid / "home" / owned[2:]
    return paths.STORE / rid / "config" / owned


def repo_rel(rel: str, what: str) -> str:
    """A path inside the fetched repo (or another folder shell-hub copies
    from) taken from recipe data: relative, no "..". "" and "." mean the
    folder itself."""
    if not isinstance(rel, str) or os.path.isabs(rel) or "\0" in rel \
            or ".." in rel.replace("\\", "/").split("/"):
        raise RecipeError(f"{what} {rel!r}: must be a relative path without ..")
    return rel


def _inside(p: Path, root: Path, *, entry: bool = False) -> bool:
    """p's real location is inside root's. With `entry`, a link counts where
    it sits (its folder), not where it points: removing it touches only that."""
    real = os.path.realpath(p.parent if entry and p.is_symlink() else p)
    r = os.path.realpath(root)
    return real == r or real.startswith(r + os.sep)


def source_dir(r: Recipe, fetch: bool = True) -> Path:
    """The repo checkout: the dev clone in upstream/ if present, else a cached clone."""
    up = r.data.get("upstream", "")
    if not up:
        raise ValueError(f"{r.id}: no upstream")
    name = up.replace("/", "__")
    dev = paths.UPSTREAM / name
    if dev.is_dir():
        _submodules(r, dev, fetch)
        return dev
    cache = paths.CACHE / name
    commit = r.data.get("commit") or ""
    if commit.startswith("-") or any(c.isspace() for c in commit):
        raise RecipeError(f"{r.id}: bad commit {commit!r}")
    if not cache.is_dir():
        if not fetch:
            raise FileNotFoundError(cache)
        cache.parent.mkdir(parents=True, exist_ok=True)
        # clone next to it and move it in only once the pinned commit is
        # checked out: a half-made clone would be used as an empty source
        tmp = cache.with_name(cache.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["git", "clone", "--filter=blob:none", "--no-checkout",
                        f"https://github.com/{up}.git", str(tmp)], check=True)
        subprocess.run(["git", "-C", str(tmp), "checkout", "--quiet", commit or "HEAD"], check=True)
        tmp.rename(cache)
    elif commit and not _at_commit(cache, commit):
        # the recipe was pinned to another commit since this clone was made
        ok = subprocess.run(["git", "-C", str(cache), "checkout", "--quiet", "--detach", commit],
                            capture_output=True).returncode == 0
        if not ok:
            if not fetch:
                raise FileNotFoundError(f"{cache}: commit {commit} not fetched (stage without --offline)")
            subprocess.run(["git", "-C", str(cache), "fetch", "--quiet", "origin"], check=True)
            subprocess.run(["git", "-C", str(cache), "checkout", "--quiet", "--detach", commit], check=True)
    _submodules(r, cache, fetch)
    return cache


def _at_commit(repo: Path, commit: str) -> bool:
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    return bool(head) and head.startswith(commit.lower())


def _used_paths(r: Recipe) -> list[str]:
    used = [f["from"] for f in r.files]
    if r.hypr.get("from"):
        used.append(r.hypr["from"])
    return [u.strip("/") for u in used]


def needed_submodules(r: Recipe, repo: Path) -> list[str]:
    """Uninitialized submodules inside the paths the recipe copies, or that a
    symlink in those paths points into (dux: quickshell/DCommon ->
    ../dux-qml-common/DCommon). Others (HyDE's tests, an nvim config behind
    an ssh URL) are left alone."""
    st = subprocess.run(["git", "-C", str(repo), "submodule", "status"],
                        capture_output=True, text=True).stdout
    missing = [l.split()[1] for l in st.splitlines() if l.startswith("-") and len(l.split()) > 1]
    if not missing:
        return []
    used = _used_paths(r)
    targets: set[str] = set()
    for u in used:
        base = repo / u
        if not base.exists():
            continue
        links = [base] if base.is_symlink() else [p for p in base.rglob("*") if p.is_symlink()]
        for l in links:
            t = os.path.normpath(os.path.join(os.path.dirname(l), os.readlink(l)))
            if t.startswith(str(repo) + "/"):
                targets.add(os.path.relpath(t, repo))

    def inside(a: str, b: str) -> bool:
        return b in ("", ".") or a == b or a.startswith(b + "/")
    return [m for m in missing
            if any(inside(m, u) or inside(u, m) for u in used) or any(inside(t, m) for t in targets)]


def _submodules(r: Recipe, repo: Path, fetch: bool) -> None:
    if not (repo / ".gitmodules").is_file():
        return
    need = needed_submodules(r, repo)
    if not need:
        return
    if not fetch:
        raise FileNotFoundError(f"{repo}: git submodule(s) {', '.join(need)} not fetched "
                                f"(stage without --offline)")
    subprocess.run(["git", "-C", str(repo), "submodule", "update", "--init", "--recursive",
                    "--depth", "1", "--", *need], check=True)


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir() and dst.is_dir():
        # overlay onto an existing tree: clear files the overlay replaces
        for f in src.rglob("*"):
            if f.is_dir() and not f.is_symlink():
                continue
            t = dst / f.relative_to(src)
            if t.is_symlink() or t.is_file():
                t.unlink()
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".git"))
        _materialise_escaping_links(src, dst)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)


def _materialise_escaping_links(src: Path, dst: Path) -> None:
    """A relative symlink that points out of the copied tree (into another part
    of the repo) would dangle once the tree is symlinked into ~/.config:
    replace it with a copy of what it points to. Absolute links (to system
    paths or $HOME) stay links."""
    root = os.path.realpath(src)
    for link in [p for p in dst.rglob("*") if p.is_symlink()]:
        rel = link.relative_to(dst)
        orig = src / rel
        if not orig.is_symlink() or os.path.isabs(os.readlink(orig)):
            continue
        real = os.path.realpath(orig)
        if real == root or real.startswith(root + os.sep) or not os.path.exists(real):
            continue
        link.unlink()
        if os.path.isdir(real):
            shutil.copytree(real, link, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        else:
            shutil.copy2(real, link)


class AnimePatchError(RuntimeError):
    """An [anime] patch didn't apply: the profile would keep what it removes."""


def _patch_file(patch: str) -> Path:
    return paths.RECIPES / "patches" / repo_rel(patch, "patch")


def _delete(r: Recipe, work: Path, log: list, patterns: list, key: str, tag: str) -> None:
    for rel in patterns:
        repo_rel(rel, key)
        # never through a link out of the working copy (a repo symlink to
        # $HOME would make `x/*` match the user's own files)
        hits = sorted((p for p in work.glob(rel) if _inside(p, work, entry=True)), reverse=True)
        if not hits:
            # upstream moved or renamed it: the feature may now be elsewhere
            log.append(f"{tag}: WARNING delete pattern matched nothing: {rel}")
        for p in hits:
            if p == work:
                raise RecipeError(f"{r.id}: {key} {rel!r} matches the whole repo")
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink(missing_ok=True)
            log.append(f"{tag}: deleted {p.relative_to(work)}")


def _remove_anime(r: Recipe, work: Path, log: list) -> None:
    # top-level `delete`: files left out for other reasons (prebuilt binaries
    # without source, upstream installers), so the credits don't call them anime
    _delete(r, work, log, r.get("delete", default=[]) or [], "delete", "removed")
    _delete(r, work, log, r.get("anime", "delete", default=[]) or [], "[anime] delete", "anime")
    for patch in r.get("anime", "patches", default=[]) or []:
        pf = _patch_file(patch)
        res = subprocess.run(["patch", "-p1", "--forward", "--batch", "--no-backup-if-mismatch", "-i", str(pf)],
                             cwd=work, capture_output=True, text=True)
        if res.returncode != 0:
            raise AnimePatchError(f"{r.id}: anime patch {patch} does not apply, so the "
                                  f"profile is not staged:\n{(res.stdout + res.stderr)[-600:]}")
        fuzzy = [l.strip() for l in res.stdout.splitlines() if "fuzz" in l or "offset" in l]
        log.append(f"anime: patch {patch}: ok" + (f" (upstream moved: {'; '.join(fuzzy)[:200]})" if fuzzy else ""))
    for patch in r.get("patches", default=[]) or []:  # Fedora fixes, adapter hooks
        pf = _patch_file(patch)
        res = subprocess.run(["patch", "-p1", "--forward", "--batch", "--no-backup-if-mismatch", "-i", str(pf)],
                             cwd=work, capture_output=True, text=True)
        log.append(f"patch {patch}: {'ok' if res.returncode == 0 else 'FAILED ' + res.stdout[-300:]}")


COMMON_HOOK = """
-- shell-hub: common layer (monitors, keyboard, cursor) shared by every profile.
do
  local x = os.getenv("XDG_CONFIG_HOME")
  if not x or x:sub(1, 1) ~= "/" then x = (os.getenv("HOME") or "") .. "/.config" end
  local f = x .. "/shell-hub/common/common.lua"
  local fh = io.open(f, "r")
  if fh then fh:close(); dofile(f) end
end
"""
GLOBAL_HOOK = """
-- shell-hub: global layer (settings and keybinds every shell gets), for a
-- profile that leaves the common layer out.
do
  local x = os.getenv("XDG_CONFIG_HOME")
  if not x or x:sub(1, 1) ~= "/" then x = (os.getenv("HOME") or "") .. "/.config" end
  local f = x .. "/shell-hub/common/global_apply.lua"
  local fh = io.open(f, "r")
  if fh then fh:close(); dofile(f) end
end
"""


def _lua_str(v: str) -> str:
    """A Lua long-bracket literal that can hold any text."""
    n = 2
    while f"]{'=' * n}]" in v:
        n += 1
    return f"[{'=' * n}[{v}]{'=' * n}]"


def profile_lua(r: Recipe) -> str:
    """shellhub_profile.lua: the recipe's own binds (data in [[hypr.binds]])
    and its autostart, for the generic base."""
    out = ["-- Generated by shell-hub from recipes/%s.toml; edit the recipe, not this file." % r.id]
    for b in r.hypr.get("binds", []):
        if b.get("disabled"):
            continue
        import re as _re
        mods = " + ".join(m for m in _re.split(r"[\s+_]+", b.get("mods", "SUPER").upper()) if m)
        key = b["key"]
        combo = f"{mods} + {key}" if mods else key
        if "dispatch" in b:
            action = b["dispatch"]          # a Lua hl.dsp.* expression
        else:
            action = f"hl.dsp.exec_cmd({_lua_str(b['cmd'])})"
        extra = "".join(f", {k} = {'true' if v is True else 'false' if v is False else _lua_str(str(v)) if isinstance(v, str) else v}"
                        for k, v in (b.get("opts") or {}).items())
        opts = f"{{ description = {_lua_str(b.get('desc', ''))}{extra} }}"
        out.append(f"pcall(hl.unbind, {_lua_str(combo)})")
        out.append(f"hl.bind({_lua_str(combo)}, {action}, {opts})")
    if r.start:
        out.append('hl.on("hyprland.start", function()')
        for c in r.start:
            out.append(f"  hl.exec_cmd({_lua_str(c)})")
        out.append("end)")
    if r.hypr.get("lua"):
        out.append(r.hypr["lua"])
    return "\n".join(out) + "\n"


def stage(r: Recipe, *, fetch: bool = True) -> dict:
    """Build STORE/<id> from the repo. Replaces an older staged copy."""
    if r.data.get("adopt"):
        raise ValueError(f"{r.id} is an adopted profile; use `shell-hub adopt`")
    if r.get("addon", "system", default=False):
        raise ValueError(f"{r.id} is a system-wide add-on; the installer handles it")
    r.owned_paths()             # bad paths and `requires` loops fail here, before any work
    src = source_dir(r, fetch)
    log: list[str] = []
    dest = paths.STORE / r.id
    tmp_dest = paths.STORE / f".{r.id}.new"
    shutil.rmtree(tmp_dest, ignore_errors=True)
    # overlays: start from a copy of each required profile's staged tree
    from .recipe import load as _load
    for req in r.requires:
        if not (paths.STORE / req).is_dir():
            stage(_load(req), fetch=fetch)
        for sub in ("config", "home"):
            if (paths.STORE / req / sub).is_dir():
                shutil.copytree(paths.STORE / req / sub, tmp_dest / sub, symlinks=True, dirs_exist_ok=True)
        log.append(f"layered on {req}")
    with tempfile.TemporaryDirectory(prefix=f"shell-hub-{r.id}-") as td:
        work = Path(td) / "repo"
        shutil.copytree(src, work, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        _remove_anime(r, work, log)
        # an add-on that patches a shell the profile runs from a system dir
        # (caelestia-hud on the packaged Caelestia) starts from a copy of it
        for key, seed_src in (r.get("addon", "seed", default={}) or {}).items():
            sp = Path(os.path.expanduser(seed_src))
            if sp.is_dir():
                shutil.copytree(sp, store_path(f".{r.id}.new", key), symlinks=True, dirs_exist_ok=True)
                log.append(f"seeded {key} from {seed_src}")
            else:
                log.append(f"seed {seed_src} missing: {key} not seeded")
        for f in r.files:
            s = work / repo_rel(f["from"], "[[files]] from")
            if not s.exists():
                log.append(f"MISSING file {f['from']}")
                continue
            _copy(s, store_path(f".{r.id}.new", f["to"]))
        h = r.hypr
        fmt = h.get("format", "none")
        if h.get("base"):                   # shell-hub base config (no upstream one)
            hdst = store_path(f".{r.id}.new", "hypr")
            if "/" in h["base"] or h["base"] in ("", ".", ".."):
                raise RecipeError(f"{r.id}: [hypr] base {h['base']!r} is not a folder name in recipes/hypr")
            _copy(paths.RECIPES / "hypr" / h["base"], hdst)
            (hdst / "shellhub_profile.lua").write_text(profile_lua(r))
            fmt = "lua"
        elif fmt != "none" and h.get("from"):
            hsrc = work / repo_rel(h["from"], "[hypr] from")
            hdst = store_path(f".{r.id}.new", "hypr")
            _copy(hsrc, hdst)
            if fmt == "conf":
                from . import conf2lua
                entry = hdst / repo_rel(h.get("entry", "hyprland.conf"), "[hypr] entry")
                rep = conf2lua.convert(str(entry), str(hdst))
                log.append(f"conf2lua: {json.dumps(rep.get('summary', rep) if isinstance(rep, dict) else str(rep))[:400]}")
        # install-time symlinks upstream installers create ([[links]] in the recipe)
        for ln in r.data.get("links", []):
            lp = store_path(f".{r.id}.new", ln["path"])
            if not (lp.exists() or lp.is_symlink()):
                lp.parent.mkdir(parents=True, exist_ok=True)
                lp.symlink_to(os.path.expandvars(ln["target"]))
                log.append(f"link {ln['path']} -> {ln['target']}")
        if fmt != "none":
            hdir = store_path(f".{r.id}.new", "hypr")
            # files the config globs for but upstream ships none of
            for rel in h.get("ensure_files", []):
                f = hdir / repo_rel(rel, "[hypr] ensure_files")
                if not _inside(f.parent, hdir):
                    continue
                if not f.exists():
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text("-- placeholder created by shell-hub\n")
            # Hyprland 0.57 range fixes (values older configs still use)
            for f in hdir.rglob("*.lua"):
                if f.is_symlink():
                    continue
                t = f.read_text(errors="replace")
                n = re.sub(r"(render_power\s*=\s*)([5-9])\b", r"\g<1>4", t)
                if n != t:
                    f.write_text(n)
                    log.append(f"fix: render_power clamped to 4 in {f.relative_to(hdir)}")
            main = hdir / "hyprland.lua"
            if main.exists():
                with open(main, "a") as fh:
                    # the common layer runs the global layer itself
                    fh.write(COMMON_HOOK if h.get("common", True) else GLOBAL_HOOK)
        commit = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
    _rewrite_legacy_hyprctl(tmp_dest, log)
    _addon_overlays(r, tmp_dest, log)
    _apply_gpu(tmp_dest, log)
    manifest = {"id": r.id, "commit": commit, "staged": time.strftime("%Y-%m-%d %H:%M:%S"),
                "owned": r.owned_paths(), "log": log, "files": _built_files(tmp_dest)}
    (tmp_dest).mkdir(parents=True, exist_ok=True)
    if dest.is_dir():
        _carry_over(dest, tmp_dest, manifest["files"], log)
    (tmp_dest / "manifest.json").write_text(json.dumps(manifest, indent=2))
    _swap_in(tmp_dest, dest)
    return manifest


SCRIPT_SUFFIXES = {".sh", ".bash", ".zsh", ".fish"}
SHEBANG = re.compile(rb"^#!\S*?(?:/env\s+)?(?:\S*/)?(?:ba|z|da|k|mk|fi)?sh\b")
DOC_SUFFIXES = {".md", ".txt", ".orig", ".rej", ".html", ".svg", ".png", ".jpg", ".webp", ".gif"}


def _apply_gpu(root: Path, log: list) -> None:
    """The other vendors' GPU variables off ([system] gpu, data/gpu_env.toml)."""
    from . import gpu
    g = gpu.chosen()
    if not g:
        return
    for f, off, _on in gpu.apply_tree(root, g):
        log.append(f"gpu ({g}): {off} line(s) for other graphics cards turned off in {f.relative_to(root)}")


def _rewrite_legacy_hyprctl(root: Path, log: list) -> None:
    """Hyprland 0.57.2 only takes Lua after `hyprctl dispatch` and has no
    `hyprctl keyword`: upstream scripts written for hyprlang fail silently
    (`hyprctl dispatch dpms off` in a hypridle.conf never blanks the screen).
    Rewrite the calls the converter is sure about in shell scripts and
    hypridle/hyprlock confs; list what's left (quoted in QML, JSON, Python,
    or using shell variables) in the stage log."""
    from .conf2lua import LEGACY_HYPRCTL, rewrite_hyprctl_text
    rewrites = files = 0
    left: list[str] = []
    for f in root.rglob("*"):
        if f.is_symlink() or not f.is_file() or f.suffix in DOC_SUFFIXES or f.name.endswith("-report.json"):
            continue
        try:
            if f.stat().st_size > 1_000_000:
                continue
            raw = f.read_bytes()
        except OSError:
            continue
        if b"hyprctl" not in raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        rel = str(f.relative_to(root))
        script = (f.suffix in SCRIPT_SUFFIXES or SHEBANG.match(raw)
                  or re.match(r"^hypr(idle|lock)[^/]*\.conf$", f.name))
        if script:
            new, rw, rest = rewrite_hyprctl_text(text, rel)
            if rw:
                mode = f.stat().st_mode
                f.write_text(new)
                os.chmod(f, mode)
                rewrites += len(rw)
                files += 1
            left += [x["where"] for x in rest]
        else:
            left += [f"{rel}:{i + 1}" for i, l in enumerate(text.split("\n"))
                     if LEGACY_HYPRCTL.search(l) and not l.lstrip().startswith(("#", "//", "--"))]
    if rewrites:
        log.append(f"hyprctl: rewrote {rewrites} legacy dispatch/keyword calls in {files} scripts to 0.57.2 Lua")
    if left:
        log.append(f"hyprctl: {len(left)} legacy calls left (quoted or with shell variables; they fail on "
                   f"0.57.2): " + ", ".join(left[:8]) + (" ..." if len(left) > 8 else ""))


def _digest(f: Path) -> str:
    if f.is_symlink():
        return "link:" + os.readlink(f)
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _built_files(root: Path) -> dict[str, str]:
    """Every file (and symlink) a stage built -> its hash: the baseline the
    next stage compares against."""
    out = {}
    for sub in ("config", "home"):
        if (root / sub).is_dir():
            for f in (root / sub).rglob("*"):
                if f.is_symlink() or not f.is_dir():
                    out[str(f.relative_to(root))] = _digest(f)
    return dict(sorted(out.items()))


def _previous_build(dest: Path) -> tuple[dict[str, str] | None, float]:
    """The files the previous stage built (-> hash, or "" when that stage
    only listed them), or, for a store staged before manifests listed them,
    None and a time: files not modified after it were built then, later ones
    were written afterwards."""
    try:
        m = json.loads((dest / "manifest.json").read_text())
    except (OSError, ValueError):
        return None, 0.0
    if isinstance(m.get("files"), dict):
        return m["files"], 0.0
    if isinstance(m.get("files"), list):
        return {f: "" for f in m["files"]}, 0.0
    try:
        return None, time.mktime(time.strptime(m.get("staged", ""), "%Y-%m-%d %H:%M:%S")) + 2
    except ValueError:
        return None, 0.0


def _carry_over(dest: Path, new: Path, built_now: dict[str, str], log: list) -> None:
    """What a re-stage keeps from the previous copy:
    - files the shell created at runtime (state, generated colors): files the
      previous stage didn't build and the fresh build doesn't have;
    - edits to built files (settings center, by hand, the shell rewriting its
      own config) where upstream didn't change the file: the edited copy
      replaces the fresh one. If upstream changed it too, the fresh one wins
      and the edited copy is saved under STORE/<id>/conflicts/.
    Files the previous stage built and this one doesn't (removed upstream, by
    an anime rule, by a disabled add-on) are dropped."""
    built_before, cutoff = _previous_build(dest)
    kept = edits = 0
    conflicts = []
    if (dest / "conflicts").is_dir():
        shutil.copytree(dest / "conflicts", new / "conflicts", symlinks=True, dirs_exist_ok=True)
    for sub in ("config", "home"):
        old_root = dest / sub
        if not old_root.is_dir():
            continue
        for f in old_root.rglob("*"):
            if f.is_dir() and not f.is_symlink():
                continue
            rel = str(f.relative_to(dest))
            n = new / rel
            if not _inside(n.parent, new):
                continue                        # never write through a link out of the build
            fresh = n.exists() or n.is_symlink()
            if built_before is not None and rel in built_before:
                base = built_before[rel]
                if not base or not fresh or n.is_dir() and not n.is_symlink():
                    continue                    # no baseline, or gone upstream
                mine = _digest(f)
                if mine == base or mine == built_now.get(rel):
                    continue                    # not edited, or same as the new build
                if built_now.get(rel) == base:
                    n.unlink()
                    shutil.copy2(f, n, follow_symlinks=False)
                    edits += 1
                else:
                    c = new / "conflicts" / rel
                    c.parent.mkdir(parents=True, exist_ok=True)
                    if c.exists() or c.is_symlink():
                        c.unlink()
                    shutil.copy2(f, c, follow_symlinks=False)
                    conflicts.append(rel)
                continue
            if built_before is None and f.lstat().st_mtime <= cutoff:
                continue                        # built by a stage without a file list
            if not fresh:
                n.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, n, follow_symlinks=False)
                kept += 1
    if kept:
        log.append(f"kept {kept} runtime files from the previous stage")
    if edits:
        log.append(f"kept your edits to {edits} files upstream didn't change")
    for rel in conflicts:
        log.append(f"WARNING upstream changed {rel}, which had been edited: the new version is "
                   f"used, the edited one is in conflicts/{rel}")


def enabled_addons(rid: str) -> list[str]:
    try:
        st = json.loads(paths.STATE.read_text())
    except (OSError, ValueError):
        return []
    return st.get("addons", {}).get(rid, [])


def _addon_overlays(r: Recipe, tmp_dest: Path, log: list) -> None:
    """Enabled add-ons whose files go inside a path this profile owns
    (caelestia-hud's modules/background inside cykler-caelestia's
    quickshell/caelestia) are copied into the profile's tree here, from the
    add-on's own staged copy. Linking them would write through the
    profile's symlink into its store."""
    if not enabled_addons(r.id):
        return
    from . import addon
    from .recipe import load as _load
    for aid in enabled_addons(r.id):
        try:
            a = _load(aid)
        except FileNotFoundError:
            log.append(f"add-on {aid}: no recipe")
            continue
        for to in addon.split(a, r)[1]:
            s = store_path(aid, to)
            if not (s.exists() or s.is_symlink()):
                log.append(f"add-on {aid}: {to} not staged")
                continue
            _copy(s, store_path(tmp_dest.name, to))
            log.append(f"add-on {aid}: {to}")


def _swap_in(new: Path, dest: Path) -> None:
    """Put the fresh build in place. The active profile's links point into
    `dest`, so it must never be missing: exchange the two directories in one
    step (renameat2 RENAME_EXCHANGE), then delete the old one. Without
    renameat2, two renames leave a gap of microseconds instead of the time
    an rmtree of the old copy takes."""
    if not dest.exists():
        new.rename(dest)
        return
    import ctypes
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        AT_FDCWD, RENAME_EXCHANGE = -100, 2
        ok = libc.renameat2(AT_FDCWD, bytes(new), AT_FDCWD, bytes(dest), RENAME_EXCHANGE) == 0
    except (AttributeError, OSError):
        ok = False
    if ok:
        shutil.rmtree(new, ignore_errors=True)  # `new` now holds the old copy
        return
    old = dest.with_name(f".{dest.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    dest.rename(old)
    new.rename(dest)
    shutil.rmtree(old, ignore_errors=True)
