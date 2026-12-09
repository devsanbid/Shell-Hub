"""Fedora dependencies of a set of recipes: dnf packages, COPRs, ~/.local builds."""
from __future__ import annotations

import json
import shlex
import subprocess

from . import recipe


def installed() -> set[str]:
    out = subprocess.run(["rpm", "-qa", "--qf", "%{NAME}\n"], capture_output=True, text=True).stdout
    return set(out.split())


def collect(ids: list[str]) -> dict:
    return collect_from([recipe.load(rid) for rid in ids], installed())


def collect_from(recipes: list, have: set[str] = frozenset()) -> dict:
    """Merge the [deps] of loaded recipes. Pure: `have` is the installed set.
    Keys: dnf, copr (still-missing packages per repo), copr_all (every package
    named per repo), named (every package named anywhere, installed or not),
    local, flatpak. Which COPRs are really used is installer_plan's policy."""
    dnf, copr, local, flatpak = set(), {}, {}, set()
    for r in recipes:
        d = r.data.get("deps", {})
        dnf.update(d.get("dnf", []))
        for c in d.get("copr", []):
            copr.setdefault(c["repo"], set()).update(c.get("packages", []))
        for l in d.get("local", []):
            local.setdefault(l["name"], l)
        flatpak.update(d.get("flatpak", []))
    copr_pkgs = set().union(*copr.values()) if copr else set()
    return {
        "dnf": sorted(p for p in dnf if p not in have and p not in copr_pkgs),
        "copr": {k: sorted(p for p in v if p not in have) for k, v in sorted(copr.items())},
        "copr_all": {k: sorted(v) for k, v in sorted(copr.items())},
        "named": sorted(dnf | copr_pkgs),
        "local": list(local.values()),
        "flatpak": sorted(flatpak),
    }


def render(ids: list[str], fmt: str = "dnf") -> str:
    """`shell-hub deps`: the root and Flatpak part of the installer's plan for
    these recipes (same COPR policy, quickshell handling and flags)."""
    if fmt == "json":
        return json.dumps(collect(ids), indent=2)
    from . import installer_plan as ip
    plan = ip.build_plan([recipe.load(rid) for rid in ids], [], have=installed(),
                         copr_enabled=ip.enabled_coprs(), copr_present=set(ip.copr_states()),
                         have_flatpaks=ip.installed_flatpaks(), run_setup=False)
    lines = []
    if fmt == "script":
        lines += ["#!/usr/bin/env bash", "# run as yourself; sudo asks for the password", "set -uo pipefail"]
    for s in plan.steps:
        if s.kind == "stage":
            continue
        if s.argv is None:
            lines.append(f"# manual: {s.title}: {s.detail}")
        else:
            lines.append(("sudo " if s.privileged else "") + shlex.join(s.argv))
    for repo, why in plan.ignored_coprs:
        lines.append(f"# COPR {repo} left out: {why}")
    for p, why in plan.left_out.items():
        lines.append(f"# {p} left out: {why}")
    return "\n".join(lines)
