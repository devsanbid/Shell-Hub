"""The installer in a terminal: the same plan as the GUI, printed and run
step by step, with every command and its output visible.

    shell-hub install --cli [id ...] [--all] [--yes] [--dry-run]
    ./install.sh --cli [id ...]

With no ids it lists the shells, add-ons and apps and asks which to install.
Root steps run through one `sudo bash` script (one password prompt, on the
terminal); user steps (AUR builds, staging) run as you with their output
streamed. Ctrl+C stops after the current command, like Cancel in the GUI.
"""
from __future__ import annotations

import json
import os
import re
import sys
import textwrap

from . import deps, distro, gpu, installer_plan as ip, paths, recipe
from .gui import runner as runner_mod

GROUP_LABELS = {"shell": "Shells", "rice": "Rices", "profile": "Profiles",
                "addon": "Add-ons", "app": "Apps"}
MAX_SHOWN = 180


def _say(text: str = "") -> None:
    print(text, flush=True)


def _wrap(text: str, indent: str = "  ", width: int = 100) -> str:
    return textwrap.fill(text, width=width, initial_indent=indent,
                         subsequent_indent=indent)


def _choices(recipes: list[recipe.Recipe]) -> list[recipe.Recipe]:
    """Every recipe the picker offers, in display order: switchable ones
    (forks after their parent), then add-ons, then apps."""
    cat = ip.catalog(recipes)
    out: list[recipe.Recipe] = []
    for g in ip.SWITCHABLE:
        for e in cat["switchable"].get(g, []):
            out.append(e.recipe)
            out.extend(c.recipe for c in e.children)
    for _parent, items in sorted(cat["addons"].items()):
        out.extend(items)
    out.extend(cat["apps"])
    return out


def _print_menu(choices: list[recipe.Recipe]) -> None:
    last = None
    for i, r in enumerate(choices, 1):
        group = GROUP_LABELS.get(r.group, r.group.title())
        if group != last:
            _say(f"\n{group}:")
            last = group
        parent = f" (for {r.parent})" if r.parent else ""
        marks = []
        if ip.in_store(r.id):
            marks.append("installed")
        marks.append(ip.status(r))
        desc = r.data.get("description", "")
        line = f"{i:3}) {r.name} [{r.id}]{parent}  ({', '.join(marks)})"
        if desc:
            line += f" - {desc}"
        if len(line) > 110:
            line = line[:107] + "..."
        _say(line)


def _number_choices(choices: list[recipe.Recipe]) -> dict[str, int]:
    return {r.id: i for i, r in enumerate(choices, 1)}


def parse_selection(text: str, choices: list[recipe.Recipe]) -> list[str]:
    """Ids picked by number, range, id, comma/space separated, or `all`.

    `all` means every shell/rice/profile (not add-ons or apps). Raises
    ValueError for anything not in the menu.
    """
    by_id = {r.id: r for r in choices}
    numbers = _number_choices(choices)
    out: list[str] = []

    def add(r: recipe.Recipe):
        if r.id not in out:
            out.append(r.id)

    tokens = [t for t in re.split(r"[\s,]+", text.strip()) if t]
    if not tokens:
        return []
    for tok in tokens:
        low = tok.lower()
        if low in ("all", "*"):
            for r in choices:
                if r.group in ip.SWITCHABLE:
                    add(r)
            continue
        m = re.fullmatch(r"(\d+)-(\d+)", tok)
        if m:
            lo, hi = sorted((int(m.group(1)), int(m.group(2))))
            for n in range(lo, hi + 1):
                r = next((x for x in choices if numbers[x.id] == n), None)
                if r is None:
                    raise ValueError(f"no number {n} (the list ends at {len(choices)})")
                add(r)
            continue
        if tok.isdigit():
            n = int(tok)
            r = next((x for x in choices if numbers[x.id] == n), None)
            if r is None:
                raise ValueError(f"no number {n} (the list ends at {len(choices)})")
            add(r)
            continue
        if tok in by_id:
            add(by_id[tok])
            continue
        near = [x for x in by_id if low in x.lower()]
        hint = f"; did you mean {', '.join(sorted(near)[:4])}?" if near else ""
        raise ValueError(f"unknown id {tok!r}{hint}")
    return out


def _pick_interactive(choices: list[recipe.Recipe]) -> list[str]:
    _print_menu(choices)
    _say()
    _say("Enter numbers or ids separated by spaces or commas (e.g. 1 4 12).")
    _say("`all` selects every shell; Enter selects nothing.")
    while True:
        try:
            text = input("Install which? ")
        except EOFError:
            return []
        try:
            picked = parse_selection(text, choices)
        except ValueError as e:
            _say(f"  {e}")
            continue
        if not picked:
            _say("Nothing selected.")
            return []
        return picked


def _resolve_ids(ids: list[str], choices: list[recipe.Recipe]) -> list[str]:
    text = " ".join(ids)
    try:
        picked = parse_selection(text, choices)
    except ValueError as e:
        raise SystemExit(f"shell-hub install: {e}") from None
    if not picked:
        raise SystemExit("shell-hub install: no recipes given")
    return picked


def _pick_extras(spec: str | None, no_extras: bool) -> list[dict]:
    extras = ip.extras_for(ip.load_extras())
    if no_extras:
        return []
    if spec is None:
        return [e for e in extras if e.get("default")]
    wanted = {t for t in re.split(r"[\s,]+", spec.strip()) if t}
    if not wanted:
        return [e for e in extras if e.get("default")]
    if "all" in wanted:
        return extras
    known = {e["id"]: e for e in extras}
    bad = sorted(wanted - set(known))
    if bad:
        raise SystemExit(f"shell-hub install: unknown extra {', '.join(bad)} "
                         f"(known: {', '.join(sorted(known))})")
    return [e for e in extras if e["id"] in wanted]


def _pick_gpu(vendor: str | None) -> tuple[str, list[str]]:
    table = gpu.vendors()
    found = gpu.detect(table=table)
    if vendor:
        vid = gpu.suggested(found) if vendor == "detect" else vendor.lower()
        if vid not in table:
            raise SystemExit(f"shell-hub install: unknown graphics card {vendor!r}; "
                             f"choose one of {', '.join(table)} or detect")
        return vid, found
    chosen = gpu.chosen()
    vid = ((chosen if chosen in table else None) or gpu.suggested(found)
           or next(iter(table), ""))
    return vid, found


def _short(text: str, limit: int = MAX_SHOWN) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _print_plan(plan: ip.Plan, extras: list[dict], gpu_id: str, gpu_found: list[str]) -> None:
    p = plan
    label = distro.label(p.distro)
    on_arch = p.distro == distro.ARCH
    _say()
    _say("=" * 72)
    _say(f"Plan for {label}")
    _say("=" * 72)
    _say(f"Profiles: {', '.join(p.profiles) or '-'}")
    if extras:
        _say(f"Extras:   {', '.join(e.get('title', e['id']) for e in extras)}")
    chosen = gpu.vendors().get(gpu_id, {}).get("label", gpu_id or "-")
    found = ", ".join(gpu.vendors().get(v, {}).get("label", v) for v in gpu_found) or "nothing detected"
    _say(f"Graphics: {chosen} (detected: {found})")
    _say(f"Packages: {len(p.packages)} {label}" + (f", {len(p.aur)} AUR" if on_arch else ""))
    if p.flatpaks:
        _say(f"Flatpaks: {len(p.flatpaks)}")
    if p.left_out:
        _say(f"Left out: {len(p.left_out)} (see below)")

    if p.packages:
        _say("\nPackages:")
        _say(_wrap(" ".join(p.packages)))
    if p.aur:
        _say("\nAUR (built with yay/paru as you):")
        _say(_wrap(" ".join(p.aur)))
    if p.flatpaks:
        _say("\nFlatpaks:")
        _say(_wrap(" ".join(p.flatpaks)))
    if p.left_out:
        _say("\nLeft out on purpose:")
        for name, why in sorted(p.left_out.items()):
            _say(_wrap(f"{name}: {why}"))
    if p.renamed:
        _say("\nRenamed for this distribution:")
        for name, to in sorted(p.renamed.items()):
            _say(_wrap(f"{name} -> {', '.join(to)}"))

    _say(f"\nSteps ({len(p.steps)}; {len(p.privileged)} as root, "
         f"{len(p.user)} as you):")
    for i, s in enumerate(p.steps, 1):
        _say(f"{i:3}. [{s.kind or 'step'}] {s.title}")
        if s.argv is None:
            _say(_wrap(f"(manual) {_short(s.detail)}", indent="     "))
        else:
            _say(_wrap(f"$ {_short(s.shown)}", indent="     "))
    manual = [s for s in p.steps if s.argv is None]
    if manual:
        _say(f"\n{len(manual)} of those are manual source builds / third-party tools; "
             "they are not needed to switch and are only printed for reference.")


def _confirm(question: str, default: bool = True) -> bool:
    suffix = " [Y/n] " if default else " [y/N] "
    try:
        answer = input(question + suffix).strip().lower()
    except EOFError:
        return default
    if not answer:
        return default
    return answer in ("y", "yes")


def _read_record() -> dict:
    try:
        rec = json.loads(ip.installed_record_path().read_text())
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return rec if isinstance(rec, dict) else {}


def _write_record(rec: dict) -> None:
    f = ip.installed_record_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=2))
    tmp.replace(f)


def _make_record(plan: ip.Plan):
    def record(done: set[str], before: set[str], after: set[str]) -> None:
        _write_record(ip.merge_record(_read_record(), plan, before, after, done))
    return record


def _run_plan(plan: ip.Plan, *, dry_run: bool) -> dict:
    total = len(plan.steps)
    index = {s.id: i for i, s in enumerate(plan.steps, 1)}
    by_id = {s.id: s for s in plan.steps}
    summary: dict = {}

    def emit(ev) -> None:
        nonlocal summary
        kind = ev[0]
        if kind == "log":
            text = ev[1]
            if text:
                print(text, end="" if text.endswith("\n") else "\n", flush=True)
            return
        if kind == "state":
            _, sid, state = ev
            s = by_id.get(sid)
            if s is None:
                return
            if state == "start":
                _say(f"\n[{index.get(sid, '?')}/{total}] {s.title}")
            elif state == "ok":
                _say(f"  [ok] {s.title}")
            elif state == "fail":
                _say(f"  [FAILED] {s.title}")
            elif state == "skip":
                _say(f"  [skipped] {s.title}")
            elif state == "manual":
                pass                    # the log line above already has the full detail
            return
        if kind == "done":
            summary = ev[1]

    script = None
    runner = None
    if plan.privileged and not dry_run:
        script, cancel = runner_mod.write_root_script(plan)
    else:
        cancel = None
    try:
        runner = runner_mod.Runner(
            plan, emit, dry_run=dry_run, script=script, cancel_file=cancel,
            record=_make_record(plan), terminal=True)
        runner.run()
    except KeyboardInterrupt:
        _say("\nInterrupted. The current command was stopped; checking what finished...")
        if runner:
            runner.cancel()
            summary = {
                "ok": [s for s in plan.steps if runner.results.get(s.id) == "ok"],
                "failed": [s for s in plan.steps if runner.results.get(s.id) == "fail"],
                "skipped": [s for s in plan.steps
                            if runner.results.get(s.id) in ("skip", "manual", None)],
                "missing": list(runner.missing), "canceled": True, "dry_run": dry_run,
            }
        else:
            summary = {"ok": [], "failed": [], "skipped": list(plan.steps),
                       "missing": [], "canceled": True, "dry_run": dry_run}
    finally:
        if script is not None:
            runner_mod.remove_workdir(script.parent)
    return summary


def _switch_prompt(plan: ip.Plan, summary: dict) -> None:
    if summary.get("dry_run") or summary.get("canceled") or summary.get("failed"):
        return
    done = {s.id for s in summary.get("ok", [])}
    staged = [p for p in plan.profiles if f"stage:{p}" in done]
    usable = []
    for pid in staged:
        try:
            r = recipe.load(pid)
        except (OSError, ValueError):
            continue
        if r.switchable:
            usable.append(r)
    if not usable:
        return
    _say("\nProfiles ready to switch to:")
    for i, r in enumerate(usable, 1):
        _say(f"  {i}) {r.name} [{r.id}]")
    if len(usable) == 1:
        q = f"\nSwitch to {usable[0].name} now?"
        default = True
    else:
        q = "\nSwitch to which one? (number or id, Enter to stay)"
        default = False
    if len(usable) == 1 and not _confirm(q, default=default):
        return
    if len(usable) > 1:
        try:
            text = input(q + " ").strip()
        except EOFError:
            return
        if not text:
            return
        try:
            picked = parse_selection(text, usable)
        except ValueError as e:
            _say(f"  {e}")
            return
        if not picked:
            return
        target = picked[0]
    else:
        target = usable[0].id
    _say(f"\n$ shell-hub switch {target}")
    import subprocess
    r = subprocess.run([str(paths.PROJECT / "bin" / "shell-hub"), "switch", target])
    _say("switched" if r.returncode == 0 else f"switch failed (exit {r.returncode})")


def run(*, ids: list[str] | None = None, all_shells: bool = False, yes: bool = False,
        dry_run: bool = False, gpu: str | None = None, extras: str | None = None,
        no_extras: bool = False, no_setup: bool = False,
        uninstall: bool = False) -> int:
    if os.geteuid() == 0:
        _say("Run this as your normal user; it asks for your password when it needs it.")
        return 2
    if uninstall:
        _say("The terminal installer does not uninstall yet; run ./install.sh --uninstall "
             "(the GUI lists what it added).")
        return 2

    recipes = recipe.all_recipes()
    choices = _choices(recipes)
    by_id = {r.id: r for r in recipes}

    if all_shells:
        picked = [r.id for r in choices if r.group in ip.SWITCHABLE]
    elif ids:
        picked = _resolve_ids(ids, choices)
    else:
        if not sys.stdin.isatty():
            _say("shell-hub install: no recipes given and no terminal to ask on "
                 "(name ids, or use --all).")
            return 2
        picked = _pick_interactive(choices)
    if not picked:
        return 0

    selected = [by_id[i] for i in picked if i in by_id]
    chosen_extras = _pick_extras(extras, no_extras)
    gpu_id, gpu_found = _pick_gpu(gpu)

    try:
        have = deps.installed()
    except Exception:
        have = set()
    flatpaks = ip.installed_flatpaks()
    coprs = ip.copr_states()
    qs_repo = ip.installed_from_repo(ip.QS) if ip.QS in have else ""
    plan = ip.build_plan(
        selected, chosen_extras, have=have,
        copr_enabled={r for r, on in coprs.items() if on},
        copr_present=set(coprs), have_flatpaks=flatpaks,
        have_profiles={p for p, *_ in ip.store_profiles()},
        policy=ip.load_policy(), qs_from_repo=qs_repo, gpu=gpu_id,
        run_setup=not no_setup)

    _print_plan(plan, chosen_extras, gpu_id, gpu_found)

    if not plan.steps:
        _say("\nNothing to do.")
        return 0
    if dry_run:
        _say("\nDRY RUN: the commands above are printed, never run.")
    if not yes:
        if not sys.stdin.isatty():
            _say("\nNo terminal to confirm on; run again with --yes to use this plan.")
            return 2
        if not _confirm(f"\nRun these {len(plan.steps)} steps?", default=True):
            _say("Canceled.")
            return 0

    summary = _run_plan(plan, dry_run=dry_run)
    failed = summary.get("failed", [])
    ok = summary.get("ok", [])
    skipped = summary.get("skipped", [])
    manual = [s for s in skipped if s.argv is None]
    real_skip = [s for s in skipped if s.argv is not None]
    missing = summary.get("missing", [])

    _say("\n" + "=" * 72)
    if summary.get("canceled"):
        _say("Canceled.")
    elif failed:
        _say(f"Finished with {len(failed)} problem{'s' if len(failed) > 1 else ''}.")
    elif missing:
        _say("Finished, but some packages were not installed.")
    else:
        _say("All done.")
    _say(f"{len(ok)} steps done, {len(failed)} failed, {len(real_skip)} skipped.")
    if manual:
        _say(f"{len(manual)} optional manual builds were left to you "
             "(not needed for switching; see the plan above).")
    if missing:
        tool = "pacman" if plan.distro == distro.ARCH else "dnf"
        _say(f"{len(missing)} package{'s' if len(missing) > 1 else ''} not installed "
             f"({tool} skipped: not available, or in conflict):")
        _say(_wrap(" ".join(missing)))
    for s in failed:
        _say(f"  FAILED: {s.title}  ({s.shown})")
    if dry_run:
        _say("Dry run: nothing was changed.")
        return 0
    if summary.get("canceled"):
        return 130
    _switch_prompt(plan, summary)
    return 1 if failed else 0
