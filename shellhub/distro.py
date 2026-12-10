"""Which distribution this is, and the package manager that goes with it.

Fedora and Arch (Omarchy, CachyOS, EndeavourOS and other Arch derivatives) use
the same recipes: recipes name Fedora packages, and shellhub.arch translates
those names on Arch (data/arch_packages.toml). This module is the small part
that is different everywhere else: reading the installed set, the install
command, and the AUR helper.

Nothing here writes anything; the installer's plan decides what runs.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

FEDORA = "fedora"
ARCH = "arch"
UNKNOWN = "unknown"


def identify(os_release: str) -> str:
    """The distribution id from an /etc/os-release text."""
    ids = {}
    for line in os_release.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        ids[k.strip()] = v.strip().strip('"')
    d = ids.get("ID", "")
    like = ids.get("ID_LIKE", "").split()
    if d == "fedora" or "fedora" in like:
        return FEDORA
    if d in ("arch", "omarchy") or "arch" in like:
        return ARCH
    return UNKNOWN


@lru_cache(maxsize=1)
def _detected() -> str:
    try:
        return identify(Path("/etc/os-release").read_text())
    except OSError:
        return UNKNOWN


def current() -> str:
    """The running distribution. SHELLHUB_DISTRO=fedora|arch overrides the
    detection (useful in a container or when testing both paths)."""
    override = os.environ.get("SHELLHUB_DISTRO", "").strip().lower()
    if override in (FEDORA, ARCH):
        return override
    return _detected()


def label(d: str | None = None) -> str:
    return {FEDORA: "Fedora", ARCH: "Arch", UNKNOWN: "this system"}[d or current()]


def have(d: str | None = None) -> set[str]:
    """Installed package names (rpm or pacman), or an empty set when the
    package manager cannot be read."""
    d = d or current()
    if d == FEDORA:
        cmd = ["rpm", "-qa", "--qf", "%{NAME}\n"]
    elif d == ARCH:
        cmd = ["pacman", "-Qq"]
    else:
        return set()
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=180).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return set(out.split())


def aur_helper() -> str:
    """yay or paru (Arch only), or "" when neither is installed."""
    for name in ("yay", "paru"):
        p = shutil.which(name)
        if p:
            return p
    return ""


def install_argv(d: str, packages: list[str], *, helper: str = "") -> list[str]:
    """The command that installs these already-translated package names."""
    if d == ARCH:
        if helper:
            return [helper, "-S", "--needed", "--noconfirm", *packages]
        return ["pacman", "-S", "--needed", "--noconfirm", "--", *packages]
    return ["dnf", "install", "-y", "--skip-unavailable", "--skip-broken", *packages]


def remove_argv(d: str, packages: list[str]) -> list[str]:
    if d == ARCH:
        return ["pacman", "-R", "--noconfirm", "--", *packages]
    return ["dnf", "remove", "-y", *packages]
