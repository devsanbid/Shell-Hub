"""Session tweaks the switcher relies on. Everything here is per user (under
~/.config, plus the menu entries in ~/.local/share/applications) and undone
by `shell-hub setup --undo`.

1. No D-Bus activation of notification daemons. swaync, dunst and mako each
   ship a D-Bus service file for org.freedesktop.Notifications with
   SystemdService=<name>.service. During a switch nothing owns that name for
   a second or two; a notification sent then (a shell's startup script, a
   wallpaper script) makes D-Bus start whichever of them it finds first, and
   the new shell's own notification server can't get the name. Masking the
   three user units makes that activation fail instead. Shells that run them
   directly (`swaync`, `dunst`, `mako`, and KoolDots' `systemctl --user start
   swaync.service || swaync`) are not affected.

2. No login autostart for KDE Connect and Xwayland Video Bridge. Both come
   in with the KDE packages some shells need, and both have XDG autostart
   entries without OnlyShowIn, so uwsm would start them in Hyprland at every
   login. A ~/.config/autostart entry with Hidden=true turns that off; KDE
   Connect still starts on demand through D-Bus for shells that use it.

3. App menu entries for the settings center and the installer
   (data/dev.shellhub.*.desktop), with Exec pointing at this checkout's
   bin/shell-hub: a launcher's PATH often lacks ~/.local/bin.

4. Secrets through oo7, Fedora's secret service (when oo7-daemon is
   installed). oo7-daemon starts with the graphical session, so the PAM
   helper (pam_oo7 in gdm-password) can hand it the login password within its
   120 s window and the login keyring opens without a prompt. A user D-Bus
   service file sends org.freedesktop.secrets activation to oo7-daemon.service,
   so gnome-keyring (pulled in by some shells' packages) can't take the name
   and start a second, empty keyring with a "create keyring" prompt. Its XDG
   autostarts are hidden for the same reason (they'd compete in GNOME).
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from . import paths

MASK_UNITS = ("swaync.service", "dunst.service", "mako.service")
HIDE_AUTOSTART = {
    "org.kde.kdeconnect.daemon.desktop": "KDE Connect",
    "org.kde.xwaylandvideobridge.desktop": "Xwayland Video Bridge",
    "gnome-keyring-secrets.desktop": "gnome-keyring secrets (oo7 is the secret service)",
    "gnome-keyring-ssh.desktop": "gnome-keyring SSH agent (gcr-ssh-agent is)",
    "gnome-keyring-pkcs11.desktop": "gnome-keyring PKCS#11",
}
OO7_UNIT = "oo7-daemon.service"
SECRETS_FILE = "org.freedesktop.secrets.service"
SECRETS_MARK = "# shell-hub: secrets go to oo7 (undo: shell-hub setup --undo)"
MARK = "# shell-hub: hidden by `shell-hub setup` (undo: shell-hub setup --undo)"
MENU_MARK = "# shell-hub: installed by `shell-hub setup` (undo: shell-hub setup --undo)"
MENU_ENTRIES = ("dev.shellhub.Settings.desktop", "dev.shellhub.Installer.desktop")


def _record_file() -> Path:
    return paths.ROOT / "session.json"


def _record() -> dict | None:
    """What `shell-hub setup` itself changed (units masked, units enabled), so
    --undo leaves alone what the user had done before. None for a setup run
    before the record existed: undo then goes by the files alone."""
    try:
        rec = json.loads(_record_file().read_text())
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def _remember(key: str, item: str | None = None) -> None:
    rec = _record() or {}
    items = rec.setdefault(key, []) if key else []
    if item and item not in items:
        items.append(item)
    paths.ROOT.mkdir(parents=True, exist_ok=True)
    _record_file().write_text(json.dumps(rec, indent=1))


def _ours(key: str, item: str) -> bool:
    rec = _record()
    return rec is None or item in rec.get(key, [])


def _apps_dir() -> Path:
    data = os.environ.get("XDG_DATA_HOME") or str(paths.HOME / ".local" / "share")
    return Path(data) / "applications"


def _unit_dir() -> Path:
    return paths.CONFIG / "systemd" / "user"


def _masked(unit: str) -> bool:
    p = _unit_dir() / unit
    return p.is_symlink() and os.readlink(p) == "/dev/null"


def _systemctl(*args: str) -> bool:
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True).returncode == 0
    except FileNotFoundError:
        return False


def mask_notification_units(dry: bool = False) -> list[str]:
    done = []
    for u in MASK_UNITS:
        p = _unit_dir() / u
        if _masked(u):
            continue
        if p.exists() or p.is_symlink():
            done.append(f"left {p} alone (a user unit file is there)")
            continue
        done.append(f"{'(dry) ' if dry else ''}masked {u} (no D-Bus activation)")
        if not dry:
            # `systemctl --user mask` writes the same /dev/null link and tells
            # the manager; fall back to the link alone if there's no manager
            if not _systemctl("mask", u):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.symlink_to("/dev/null")
            _remember("masked", u)
    return done


def hide_autostart(dry: bool = False) -> list[str]:
    done = []
    d = paths.CONFIG / "autostart"
    for f, name in HIDE_AUTOSTART.items():
        # gnome-keyring is the secret service on Arch: only hide it where oo7
        # is installed and takes org.freedesktop.secrets (Fedora)
        if f.startswith("gnome-keyring") and not _oo7_installed():
            continue
        p = d / f
        if p.exists():
            continue  # the user's own entry wins
        done.append(f"{'(dry) ' if dry else ''}autostart off: {name} ({p})")
        if not dry:
            d.mkdir(parents=True, exist_ok=True)
            p.write_text(f"{MARK}\n[Desktop Entry]\nType=Application\nName={name}\nHidden=true\n")
    return done


def _dbus_services_dir() -> Path:
    data = os.environ.get("XDG_DATA_HOME") or str(paths.HOME / ".local" / "share")
    return Path(data) / "dbus-1" / "services"


def _oo7_installed() -> bool:
    return Path("/usr/lib/systemd/user", OO7_UNIT).exists()


def secrets_to_oo7(dry: bool = False) -> list[str]:
    if not _oo7_installed():
        return []
    done = []
    wants = _unit_dir() / "graphical-session.target.wants" / OO7_UNIT
    if not wants.is_symlink():
        done.append(f"{'(dry) ' if dry else ''}oo7-daemon starts with the graphical session ({wants})")
        if not dry:
            wants.parent.mkdir(parents=True, exist_ok=True)
            wants.symlink_to(f"/usr/lib/systemd/user/{OO7_UNIT}")
            _remember("enabled", OO7_UNIT)
            _systemctl("daemon-reload")
    f = _dbus_services_dir() / SECRETS_FILE
    text = (f"{SECRETS_MARK}\n[D-BUS Service]\nName=org.freedesktop.secrets\n"
            f"Exec=/bin/false\nSystemdService={OO7_UNIT}\n")
    if f.exists() and not f.read_text().startswith(SECRETS_MARK):
        done.append(f"left {f} alone (not shell-hub's)")
    elif not f.exists() or f.read_text() != text:
        done.append(f"{'(dry) ' if dry else ''}org.freedesktop.secrets activates oo7 ({f})")
        if not dry:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
            _reload_dbus()
    return done


def _reload_dbus() -> None:
    try:
        subprocess.run(["busctl", "--user", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                        "org.freedesktop.DBus", "ReloadConfig"], capture_output=True, timeout=10)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass


def exec_arg(arg: str) -> str:
    """One argument of a desktop entry's Exec key (Desktop Entry spec):
    quoted when it has spaces or reserved characters (a checkout in
    "~/My Projects"), with the quoting and string-level escapes, and % as %%."""
    import re
    arg = arg.replace("%", "%%")
    if re.fullmatch(r"[A-Za-z0-9_@+=:,./%-]+", arg):
        return arg
    quoted = re.sub(r'(["`$\\])', r"\\\1", arg)       # quoting rule: \" \` \$ \\
    return '"' + quoted.replace("\\", "\\\\") + '"'  # string rule: every \ doubled


def install_menu_entries(dry: bool = False) -> list[str]:
    done = []
    exe = exec_arg(str(paths.PROJECT / "bin" / "shell-hub"))
    for f in MENU_ENTRIES:
        src, dst = paths.PROJECT / "data" / f, _apps_dir() / f
        if not src.exists():
            continue
        if dst.exists() and not dst.read_text().startswith(MENU_MARK):
            done.append(f"left {dst} alone (not shell-hub's)")
            continue
        lines = []
        for line in src.read_text().splitlines():
            if line.startswith("Exec=shell-hub"):
                line = "Exec=" + exe + line[len("Exec=shell-hub"):]
            lines.append(line)
        text = MENU_MARK + "\n" + "\n".join(lines) + "\n"
        if dst.exists() and dst.read_text() == text:
            continue
        done.append(f"{'(dry) ' if dry else ''}menu entry: {dst}")
        if not dry:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(text)
    return done


def undo(dry: bool = False) -> list[str]:
    done = []
    wants = _unit_dir() / "graphical-session.target.wants" / OO7_UNIT
    if wants.is_symlink() and os.readlink(wants) == f"/usr/lib/systemd/user/{OO7_UNIT}" \
            and _ours("enabled", OO7_UNIT):
        done.append(f"{'(dry) ' if dry else ''}removed {wants}")
        if not dry:
            wants.unlink()
            _systemctl("daemon-reload")
    f = _dbus_services_dir() / SECRETS_FILE
    if f.is_file() and f.read_text().startswith(SECRETS_MARK):
        done.append(f"{'(dry) ' if dry else ''}removed {f}")
        if not dry:
            f.unlink()
            _reload_dbus()
    for f in MENU_ENTRIES:
        p = _apps_dir() / f
        if p.is_file() and p.read_text().startswith(MENU_MARK):
            done.append(f"{'(dry) ' if dry else ''}removed {p}")
            if not dry:
                p.unlink()
    for u in MASK_UNITS:
        if _masked(u) and _ours("masked", u):
            done.append(f"{'(dry) ' if dry else ''}unmasked {u}")
            if not dry and not _systemctl("unmask", u):
                (_unit_dir() / u).unlink()
    for f in HIDE_AUTOSTART:
        p = paths.CONFIG / "autostart" / f
        if p.is_file() and p.read_text().startswith(MARK):
            done.append(f"{'(dry) ' if dry else ''}removed {p}")
            if not dry:
                p.unlink()
    if not dry:
        _record_file().unlink(missing_ok=True)
    return done


def _ran_before() -> bool:
    """An earlier `shell-hub setup` (before the record) left its marked files."""
    marked = [(paths.CONFIG / "autostart" / f, MARK) for f in HIDE_AUTOSTART]
    marked += [(_apps_dir() / f, MENU_MARK) for f in MENU_ENTRIES]
    for f, mark in marked:
        try:
            if f.is_file() and f.read_text().startswith(mark):
                return True
        except OSError:
            pass
    return False


def apply(dry: bool = False) -> list[str]:
    if not dry and _record() is None:
        # from now on undo goes by the record; after an older setup, what it
        # masked and enabled is taken as its own (undo did so before)
        legacy = _ran_before()
        _remember("")
        if legacy:
            for u in MASK_UNITS:
                if _masked(u):
                    _remember("masked", u)
            if (_unit_dir() / "graphical-session.target.wants" / OO7_UNIT).is_symlink():
                _remember("enabled", OO7_UNIT)
    return (mask_notification_units(dry) + hide_autostart(dry) + install_menu_entries(dry)
            + secrets_to_oo7(dry))
