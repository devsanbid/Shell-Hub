"""Arch Linux package names for the Fedora names recipes use.

data/arch_packages.toml is the data (rename/skip/AUR); this module applies it.
Nothing here writes anything, so the installer's plan stays pure and testable.
"""
from __future__ import annotations

import fnmatch
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import paths

DATA = paths.PROJECT / "data" / "arch_packages.toml"


@dataclass
class PackageMap:
    rename: dict[str, list[str]] = field(default_factory=dict)
    skip: dict[str, str] = field(default_factory=dict)
    aur: set[str] = field(default_factory=set)
    conflicts: dict[str, list[str]] = field(default_factory=dict)
    keep: list[str] = field(default_factory=list)

    def translate(self, names) -> tuple[list[str], dict[str, str], dict[str, list[str]]]:
        """Fedora names -> (Arch names, skipped {name: why}, renamed {name: names}).

        Names not in the table are kept as they are; most packages have the
        same name in the Arch repos. The result is de-duplicated, in order.
        """
        out: list[str] = []
        skipped: dict[str, str] = {}
        renamed: dict[str, list[str]] = {}
        for name in names:
            if name in self.skip:
                skipped[name] = self.skip[name]
                continue
            targets = list(self.rename.get(name, [name]))
            targets = [t for t in targets if t]
            if targets != [name]:
                renamed[name] = targets
            for t in targets:
                if t not in out:
                    out.append(t)
        return out, skipped, renamed

    def is_aur(self, name: str) -> bool:
        return name in self.aur

    def replaced_repo_packages(self, selected) -> dict[str, str]:
        """Repo packages to leave out because a selected AUR package replaces
        them: {repo package: AUR package}. Arch refuses a transaction that
        installs both (swaylock and swaylock-effects, qt6ct and qt6ct-kde)."""
        sel = set(selected)
        out: dict[str, str] = {}
        for aur_name, repo_names in self.conflicts.items():
            if aur_name not in sel:
                continue
            for name in repo_names:
                out.setdefault(name, aur_name)
        return out

    def keep_for_uninstall(self, fedora_keep) -> list[str]:
        """The Fedora keep list translated to Arch, plus the Arch core names.

        Globs are left alone (they may only match Fedora names) but exact names
        go through [rename] so e.g. python3-gobject keeps python-gobject.
        """
        out = list(self.keep)
        for pattern in fedora_keep:
            if any(ch in pattern for ch in "*?["):
                out.append(pattern)
            else:
                out.extend(self.rename.get(pattern, [pattern]))
        seen, uniq = set(), []
        for p in out:
            if p not in seen:
                seen.add(p)
                uniq.append(p)
        return uniq

    def match_keep(self, name: str, keep) -> bool:
        return any(fnmatch.fnmatchcase(name, p) for p in keep)


_cache: PackageMap | None = None


def load(path: Path | None = None) -> PackageMap:
    """The Arch package table. Cached for the shipped file, reloaded for a
    test-provided path so tests can use their own data."""
    global _cache
    if path is None and _cache is not None:
        return _cache
    file = path or DATA
    try:
        with open(file, "rb") as fh:
            d = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        d = {}
    m = PackageMap(
        rename={k: list(v) for k, v in d.get("rename", {}).items()},
        skip={k: str(v) for k, v in d.get("skip", {}).items()},
        aur=set(d.get("aur", [])),
        conflicts={k: list(v) for k, v in d.get("conflicts", {}).items()},
        keep=list(d.get("uninstall", {}).get("keep", [])),
    )
    if path is None:
        _cache = m
    return m
