"""shell-hub command line.

  shell-hub list                  recipes, grouped, with staged/active marks
  shell-hub status                active profile, owned paths, daemons
  shell-hub stage <id>...         fetch + build profiles into the store
  shell-hub switch <id> [--dry]   live switch
  shell-hub adopt <id>            store the current hand-made setup as a profile
  shell-hub daemons               start fallbacks for the active profile (login)
  shell-hub setup [--undo]        common layer, ~/.local/bin link, session tweaks
  shell-hub deps <id>... [--fmt dnf|json]   Dependencies (Fedora, or Arch on Arch)
  shell-hub install [--dry-run] [--uninstall]   GUI installer (libadwaita)
  shell-hub install --cli [id ...] [--all]      terminal installer: prints and runs every command
  shell-hub plugin list|status|build|on|off|remove <id>   Hyprland plugins (data/plugins.toml)
  shell-hub wallpaper use shells|<app>   who draws the wallpaper (data/wallpaper_engines.toml)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import paths, recipe, stage as stage_mod, switch as sw


def cmd_list(a):
    st = sw.read_state()
    by = {}
    for r in recipe.all_recipes():
        by.setdefault(r.group, []).append(r)
    for g in recipe.GROUPS + ("profile",):
        if g not in by:
            continue
        print(f"[{g}]")
        for r in sorted(by[g], key=lambda r: (r.parent or r.id, r.parent != "", r.id)):
            mark = "*" if st.get("active") == r.id else ("s" if (paths.STORE / r.id).is_dir() else " ")
            indent = "    " if r.parent else "  "
            print(f"{indent}{mark} {r.id:32} {r.name}  [{r.data.get('status', 'draft')}]")


def cmd_status(a):
    st = sw.read_state()
    print(json.dumps(st, indent=2))
    if not st.get("active"):
        return
    from . import procs
    try:
        r = recipe.load(st["active"])
    except (OSError, ValueError) as e:
        print(f"\nthe active profile's recipe can't be read: {e}")
        return 1
    pats = list(r.stop)
    for aid in st.get("addons", {}).get(r.id, []):
        pats += recipe.load(aid).stop
    table = procs.table()
    hits = procs.find(pats, table)
    print(f"\n{r.id} processes (its stop patterns):")
    for p in pats:
        pids = hits.get(p, [])
        print(f"  {'running' if pids else '   -   '}  {p}" +
              (f"   [{', '.join(str(x) for x in pids)}]" if pids else ""))
    fb = sw.fallbacks()
    print("\nsingle-owner daemons (who provides it; is the fallback's program running):")
    for d in ("notifications", "polkit", "idle", "wallpaper", "clipboard"):
        who = "profile" if r.provides(d) else ("fallback (shell-hub)" if d in st.get("fallbacks", {}) else "fallback (not shell-hub's)")
        run = d in fb and bool(procs.find([fb[d]["match"]], table))
        print(f"  {d:14} {who:28} {fb.get(d, {}).get('start', '?').split()[0] + ' running' if run else ''}")


def cmd_stage(a):
    ids = [r.id for r in recipe.all_recipes() if r.switchable and not r.data.get("adopt")] if a.all else a.ids
    if not ids:
        raise SystemExit("shell-hub stage: name one or more profiles, or --all")
    # a profile layered on another (`requires`) copies that one's staged tree:
    # stage the required ones first, so nothing is layered on a stale copy
    try:
        needed = {q for i in ids for q in recipe.load(i).requires}
    except (OSError, ValueError) as e:
        raise SystemExit(f"shell-hub stage: {e}") from None
    ids = [i for i in ids if i in needed] + [i for i in ids if i not in needed]
    bad = 0
    for rid in ids:
        try:
            m = stage_mod.stage(recipe.load(rid), fetch=not a.offline)
            print(f"staged {rid} @ {m['commit'][:10]}")
            from . import addon
            en = sw.read_state().get("addons", {}).get(rid, [])
            if en:
                addon.write_addons_lua(rid, en)
            for l in m["log"]:
                print(f"   {l}")
        except Exception as e:
            bad += 1
            print(f"FAILED {rid}: {e}")
    return 1 if bad else 0


def cmd_switch(a):
    sw.switch(a.id, dry=a.dry, force=a.force)


def cmd_adopt(a):
    sw.adopt(a.id, dry=a.dry)


def cmd_daemons(a):
    st = sw.read_state()
    r = recipe.load(st["active"]) if st.get("active") else None
    started = sw.ensure_daemons(r, dry=a.dry)
    if not a.dry:
        sw.write_state({**st, "fallbacks": started})


def cmd_setup(a):
    """Install the common layer, a ~/.local/bin/shell-hub link and the session
    tweaks the switcher relies on (shellhub/session.py)."""
    import shutil
    from . import session
    if a.undo:
        for l in session.undo(a.dry):
            print(l)
        return
    for l in session.apply(a.dry):
        print(l)
    if a.dry:
        return
    paths.COMMON.mkdir(parents=True, exist_ok=True)
    for f in (paths.PROJECT / "common").iterdir():
        dst = paths.COMMON / f.name
        if f.is_dir():                  # niri-overview: logic only, always the newest
            shutil.copytree(f, dst, dirs_exist_ok=True)
            print(f"installed {dst}/")
            continue
        if not f.is_file():
            continue
        if (f.name.endswith("_options.lua") or f.name == "global.lua") and dst.exists():
            continue  # user values: never overwrite
        shutil.copy2(f, dst)
        print(f"installed {dst}")
    link = paths.HOME / ".local/bin/shell-hub"
    exe = paths.PROJECT / "bin/shell-hub"
    if link.is_symlink() and not link.exists():
        link.unlink()                   # left from a checkout that moved
    if not link.exists():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(exe)
        print(f"linked {link}")
    elif link.resolve() != exe.resolve():
        print(f"left {link} alone (it is not this checkout's shell-hub)")


def cmd_addon(a):
    from . import addon
    (addon.enable if a.action == "enable" else addon.disable)(a.id, a.profile)


def cmd_deps(a):
    from . import deps
    ids = [r.id for r in recipe.all_recipes()] if a.all else a.ids
    print(deps.render(ids, a.fmt))


def cmd_install(a):
    if getattr(a, "cli", False):
        from . import terminal_install
        if a.recipes:
            paths.RECIPES = Path(a.recipes).resolve()
        return terminal_install.run(
            ids=a.ids, all_shells=a.all, yes=a.yes, dry_run=a.dry_run,
            gpu=a.gpu, extras=a.extras, no_extras=a.no_extras,
            no_setup=a.no_setup, uninstall=a.uninstall)
    from .gui import installer
    return installer.run(dry_run=a.dry_run, uninstall=a.uninstall, recipes=a.recipes)


def cmd_gpu(a):
    from . import gpu
    table = gpu.vendors()
    found = gpu.detect(table=table)
    if not a.vendor:
        cur = gpu.chosen()
        print(f"chosen:    {table[cur]['label'] if cur in table else 'not set'}")
        print(f"detected:  {', '.join(table[v]['label'] for v in found) or 'nothing known'}")
        print(f"suggested: {table[gpu.suggested(found)]['label'] if gpu.suggested(found) else '-'}")
        print(f"choices:   {', '.join(table)}")
        return 0
    vid = gpu.suggested(found) if a.vendor == "detect" else a.vendor.lower()
    if vid is None:
        raise SystemExit(f"no known graphics card detected; choose one of {', '.join(table)}")
    if vid not in table:
        raise SystemExit(f"unknown GPU {a.vendor!r}; choose one of {', '.join(table)} or detect")
    if not a.dry:
        gpu.set_choice(vid)
    changed = gpu.apply_store(vid, dry=a.dry)
    for f, off, on in changed:
        print(f"{'(dry) ' if a.dry else ''}{f.relative_to(paths.STORE)}: {off} off, {on} back on")
    print(f"graphics card: {table[vid]['label']}{' (dry run)' if a.dry else ''}; {len(changed)} files changed. "
          "Variables Hyprland already has stay until you log out and back in.")
    return 0


def cmd_plugin(a):
    from . import plugins
    if a.action == "list":
        now = plugins.hyprland_now()
        for p in plugins.specs():
            st = plugins.status(p["id"], now)
            state = ("not built" if not st["built"] else "built" if st["fits"] else
                     f"built for Hyprland {st['stamp'].get('hyprland')}: build again")
            print(f"{p['id']:<12} {'on ' if st['on'] else 'off'}  {state:<40} {p.get('title', '')} "
                  f"by {p.get('by', '?')} ({p.get('license', '?')})")
        return 0
    if not a.id:
        raise SystemExit(f"shell-hub plugin {a.action}: which plugin? ({', '.join(p['id'] for p in plugins.specs())})")
    try:
        plugins.spec(a.id)
    except KeyError as e:
        raise SystemExit(f"shell-hub plugin: {e.args[0]}") from None
    if a.action == "status":
        st = plugins.status(a.id)
        b = st["stamp"]
        print(f"on:        {st['on']}")
        print(f"loaded:    {st['loaded']}")
        print(f"built:     {b.get('built', 'no')}" + (f" from {b.get('commit', '')[:12]} for Hyprland "
                                                       f"{b.get('hyprland')}" if b else ""))
        print(f"Hyprland:  {st['now'].get('version', '?')} ({st['now'].get('commit', '')[:12]})")
        if b and not st["fits"]:
            print(f"Hyprland changed since the build: run shell-hub plugin build {a.id}")
        missing = plugins.missing_packages(a.id)
        if missing:
            print(f"to build it, first: {plugins.install_command(a.id, missing)}")
        return 0
    if a.action == "build":
        try:
            st = plugins.build(a.id, log=lambda s: print(s, end="", flush=True), commit=a.commit)
        except plugins.BuildError as e:
            raise SystemExit(f"shell-hub plugin build {a.id}: {e}\n(log: {plugins.log_path(a.id)})") from None
        if plugins.is_on(a.id):
            note = plugins.global_layer.apply_live()
            print("Hyprland reloaded: the new build is loaded" if not note else note)
        else:
            print(f"Turn it on with: shell-hub plugin on {a.id} (or in the settings center, Global page)")
        return 0
    if a.action in ("on", "off"):
        if a.action == "on" and not plugins.status(a.id)["built"]:
            print(f"note: {a.id} isn't built yet, so it loads once you run shell-hub plugin build {a.id}")
        note = plugins.set_on(a.id, a.action == "on")
        print(f"{a.id}: {a.action} in every shell" + (f" ({note})" if note else ""))
        return 0
    if a.action == "remove":
        note = plugins.remove(a.id)
        print(f"{a.id}: off, build deleted ({plugins.build_dir(a.id)})" + (f"; {note}" if note else ""))
        return 0
    return 1


def cmd_settings(a):
    from .gui import settings
    return settings.main()


def cmd_settings_key(a):
    from . import settings_key
    return settings_key.run(dry=a.dry)


def cmd_wallpaper(a):
    from . import wallpaper as W
    if a.action == "daemon":
        return W.daemon()
    if a.action in ("use", "start-engine", "pick"):
        if a.action == "use" and a.id not in [W.SHELLS, *W.engines()]:
            raise SystemExit(f"use what? {W.SHELLS} (each shell its own) or: {', '.join(W.engines())}")
        problems = (W.use_engine(a.id) if a.action == "use" else
                    W.start_engine() if a.action == "start-engine" else W.open_picker())
        for x in problems:
            print(x, file=sys.stderr)
        return 1 if problems else 0
    if a.action == "assign":
        from .recipe import all_recipes
        got = W.assign([r.id for r in all_recipes() if r.switchable])
        for rid, name in sorted(got.items()):
            print(f"{rid:18} {name}")
        return 0
    if a.action == "current":
        # monitor<TAB>picture lines ("" = every monitor): the Niri overview's backdrop
        for mon, pic in W.current_pictures(a.id).items():
            print(f"{mon}\t{pic}")
        return 0
    if a.action == "status":
        from . import global_layer as G
        g = G.load()
        print(f"folder: {W.folder(g)} ({len(W.pictures(g))} pictures)")
        eid = W.engine(g)
        print(f"drawn by: {W.engines()[eid]['title'] + ' (in every shell)' if eid else 'each shell'}"
              + (f"; not installed: {W.engines()[eid].get('install', '')}" if eid and W.engine_missing(eid) else ""))
        print(f"changer: {g['wallpaper']['change']}, every {g['wallpaper']['every_min']} min; accent: {g['accent'] or 'off'}")
        st = W._state()
        for rid, s in sorted(W.specs().items()):
            pic = g["shell_wallpapers"].get(rid, "")
            note = s.get("none", "") if not s.get("set") else ("last shown " + st[rid]["time"] if rid in st else "")
            print(f"{rid:18} {pic or '-':42.42} {note}")
        return 0
    problems = W.change(a.id) if a.action == "next" else W.apply(a.id, wait=a.wait, accent=not a.no_accent)
    for x in problems:
        print(x, file=sys.stderr)
    return 1 if problems else 0


def cmd_json_set(a):
    from .wallpaper import json_set
    json_set(a.file, a.pairs)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="shell-hub")
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("list").set_defaults(fn=cmd_list)
    s.add_parser("status").set_defaults(fn=cmd_status)
    x = s.add_parser("stage"); x.add_argument("ids", nargs="*"); x.add_argument("--all", action="store_true")
    x.add_argument("--offline", action="store_true"); x.set_defaults(fn=cmd_stage)
    x = s.add_parser("switch"); x.add_argument("id"); x.add_argument("--dry", action="store_true"); x.add_argument("--force", action="store_true"); x.set_defaults(fn=cmd_switch)
    x = s.add_parser("adopt"); x.add_argument("id"); x.add_argument("--dry", action="store_true"); x.set_defaults(fn=cmd_adopt)
    x = s.add_parser("daemons"); x.add_argument("--dry", action="store_true"); x.set_defaults(fn=cmd_daemons)
    x = s.add_parser("setup"); x.add_argument("--dry", action="store_true")
    x.add_argument("--undo", action="store_true", help="unmask the notification units, remove the autostart overrides")
    x.set_defaults(fn=cmd_setup)
    x = s.add_parser("addon"); x.add_argument("action", choices=["enable", "disable"]); x.add_argument("id")
    x.add_argument("--profile"); x.set_defaults(fn=cmd_addon)
    x = s.add_parser("install", help="install shells, add-ons and apps (GUI by default)")
    x.add_argument("--dry-run", action="store_true")
    x.add_argument("--uninstall", action="store_true"); x.add_argument("--recipes", help=argparse.SUPPRESS)
    x.add_argument("--cli", "--terminal", dest="cli", action="store_true",
                   help="run in this terminal: list/choose recipes, print the plan and every command")
    x.add_argument("ids", nargs="*", help="CLI: recipe ids to install (no ids: ask)")
    x.add_argument("--all", action="store_true", help="CLI: every shell/rice/profile")
    x.add_argument("-y", "--yes", action="store_true", help="CLI: do not ask to confirm the plan")
    x.add_argument("--gpu", help="CLI: nvidia, amd, intel or detect")
    x.add_argument("--extras", help="CLI: extra ids to turn on (comma separated, or all)")
    x.add_argument("--no-extras", action="store_true", help="CLI: install no base extras")
    x.add_argument("--no-setup", action="store_true", help="CLI: skip shell-hub setup at the end")
    x.set_defaults(fn=cmd_install)
    x = s.add_parser("deps"); x.add_argument("ids", nargs="*"); x.add_argument("--all", action="store_true")
    x.add_argument("--fmt", default="dnf", choices=["dnf", "json", "script"]); x.set_defaults(fn=cmd_deps)
    x = s.add_parser("plugin", help="Hyprland plugins shell-hub builds and loads in every shell (data/plugins.toml)")
    x.add_argument("action", choices=["list", "status", "build", "on", "off", "remove"])
    x.add_argument("id", nargs="?")
    x.add_argument("--commit", help="build this commit instead of the pinned one")
    x.set_defaults(fn=cmd_plugin)
    s.add_parser("settings", help="open the settings center").set_defaults(fn=cmd_settings)
    x = s.add_parser("settings-key", help="bind the settings center key where the active shell leaves it free (runs after each config load)")
    x.add_argument("--dry", action="store_true"); x.set_defaults(fn=cmd_settings_key)
    x = s.add_parser("wallpaper", help="each shell's own picture, the global changer and accent (global.lua)")
    x.add_argument("action", choices=["apply", "next", "daemon", "assign", "status", "current",
                                      "use", "start-engine", "pick"])
    x.add_argument("id", nargs="?", help="profile (default: the active one); for use: shells or a "
                                         "wallpaper app (data/wallpaper_engines.toml)")
    x.add_argument("--wait", type=float, default=0, help="retry for this many seconds while the shell starts")
    x.add_argument("--no-accent", action="store_true"); x.set_defaults(fn=cmd_wallpaper)
    x = s.add_parser("json-set", help="set KEY VALUE pairs in a JSON file (dotted keys; links followed)")
    x.add_argument("file"); x.add_argument("pairs", nargs="+"); x.set_defaults(fn=cmd_json_set)
    x = s.add_parser("gpu", help="show or choose the graphics card (turns the other vendors' env variables off)")
    x.add_argument("vendor", nargs="?", help="a vendor from data/gpu_env.toml, or detect")
    x.add_argument("--dry", action="store_true"); x.set_defaults(fn=cmd_gpu)
    a = p.parse_args(argv)
    try:
        return a.fn(a) or 0
    except recipe.RecipeError as e:
        raise SystemExit(f"shell-hub {a.cmd}: {e}") from None
    except FileNotFoundError as e:
        if not str(e.filename or "").endswith(".toml"):
            raise
        raise SystemExit(f"shell-hub {a.cmd}: {e.strerror} ({e.filename})") from None


if __name__ == "__main__":
    sys.exit(main())
