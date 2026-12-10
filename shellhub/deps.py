"""Dependencies of a set of recipes: system packages, COPRs, ~/.local builds.

Recipes name Fedora packages. On Arch the same names are translated through
data/arch_packages.toml (shellhub.arch), so `deps.collect_from` returns Arch
package names there; COPRs do not exist on Arch and come back empty.
"""
from __future__ import annotations

import json
import shlex
import subprocess

from . import arch, distro, recipe


def installed() -> set[str]:
    return distro.have()


def collect(ids: list[str], distro_name: str | None = None) -> dict:
    return collect_from([recipe.load(rid) for rid in ids], installed(), distro_name=distro_name)


def collect_from(recipes: list, have: set[str] = frozenset(), *,
                 distro_name: str | None = None) -> dict:
    """Merge the [deps] of loaded recipes. Pure: `have` is the installed set.

    Keys: dnf (missing system packages), copr (still-missing packages per
    repo), copr_all (every package named per repo), named (every package named
    anywhere, installed or not), local, flatpak, plus skipped/renamed/aur on
    Arch. Which COPRs are really used is installer_plan's policy.
    """
    d_name = distro_name or distro.current()
    dnf, copr, local, flatpak = set(), {}, {}, set()
    for r in recipes:
        d = r.data.get("deps", {})
        dnf.update(d.get("dnf", []))
        for c in d.get("copr", []):
            copr.setdefault(c["repo"], set()).update(c.get("packages", []))
        for l in d.get("local", []):
            local.setdefault(l["name"], l)
        flatpak.update(d.get("flatpak", []))

    if d_name == distro.ARCH:
        m = arch.load()
        mapped_dnf, skipped, renamed = m.translate(dnf)
        mapped_copr: dict[str, list[str]] = {}
        for repo, pkgs in copr.items():
            translated, sk, rn = m.translate(pkgs)
            mapped_copr[repo] = translated
            skipped.update(sk)
            renamed.update(rn)
        copr_pkgs = set().union(*mapped_copr.values()) if mapped_copr else set()
        named = sorted(set(mapped_dnf) | copr_pkgs)
        return {
            "dnf": sorted(p for p in mapped_dnf if p not in have and p not in copr_pkgs),
            "copr": {},
            "copr_all": mapped_copr,
            "named": named,
            "local": list(local.values()),
            "flatpak": sorted(flatpak),
            "skipped": skipped,
            "renamed": renamed,
            "aur": sorted(p for p in named if m.is_aur(p)),
            "distro": distro.ARCH,
        }

    copr_pkgs = set().union(*copr.values()) if copr else set()
    return {
        "dnf": sorted(p for p in dnf if p not in have and p not in copr_pkgs),
        "copr": {k: sorted(p for p in v if p not in have) for k, v in sorted(copr.items())},
        "copr_all": {k: sorted(v) for k, v in sorted(copr.items())},
        "named": sorted(dnf | copr_pkgs),
        "local": list(local.values()),
        "flatpak": sorted(flatpak),
        "skipped": {},
        "renamed": {},
        "aur": [],
        "distro": d_name,
    }


def render(ids: list[str], fmt: str = "dnf", *, extras: list[dict] = (),
           distro_name: str | None = None) -> str:
    """`shell-hub deps`: the root and Flatpak part of the installer's plan for
    these recipes (same COPR policy, quickshell handling and flags)."""
    d_name = distro_name or distro.current()
    if fmt == "json":
        return json.dumps(collect(ids, distro_name=d_name), indent=2)
    from . import installer_plan as ip
    plan = ip.build_plan([recipe.load(rid) for rid in ids], list(extras), have=installed(),
                         copr_enabled=ip.enabled_coprs(), copr_present=set(ip.copr_states()),
                         have_flatpaks=ip.installed_flatpaks(), run_setup=False,
                         distro_name=d_name)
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
