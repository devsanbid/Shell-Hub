"""Runs a Plan in a worker thread. No GTK: the caller passes `emit`, which is
called from the worker thread with events (wrap it in GLib.idle_add):

    ("state", step_id, "start" | "ok" | "fail" | "skip" | "manual")
    ("log", text)
    ("done", {"ok": [...], "failed": [...], "skipped": [...], "missing": [...],
              "canceled": bool, "dry_run": bool})

Privileged steps go through ONE `pkexec /usr/bin/bash <script>` (run where the
first of them is; the plan keeps them together; an absolute path, so pkexec
never picks a `bash` from your PATH); the script prints STEP_MARK lines
that are mapped back to rows. A terminal run (`terminal=True`) uses
`sudo bash` instead, so the password is asked for on the terminal. Everything
else runs as the user, never root.
Cancel stops the current user command, and makes the root script skip its
remaining steps (it checks a cancel file before each one; a running dnf
can't be signalled by the user). A dry run starts no process at all.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .. import distro
from .. import installer_plan as ip
from .. import paths


WORKDIR_PREFIX = "shell-hub-install-"


def make_workdir() -> Path:
    """A private (0700) temp dir for the root script and its files."""
    return Path(tempfile.mkdtemp(prefix=WORKDIR_PREFIX))


def remove_workdir(d: Path | None) -> None:
    """Remove a dir make_workdir made (a Review page built again leaves its
    old script behind otherwise). Anything else is left alone."""
    if not d:
        return
    d = Path(d)
    if d.parent == Path(tempfile.gettempdir()) and d.name.startswith(WORKDIR_PREFIX) \
            and d.is_dir() and not d.is_symlink():
        shutil.rmtree(d, ignore_errors=True)


def write_root_script(plan: ip.Plan, workdir: Path | None = None) -> tuple[Path, Path]:
    """Write the pkexec script (and plan.files) into a private temp dir.
    Returns (script, cancel_file)."""
    d = workdir or make_workdir()
    cancel = d / "cancel"
    for name, text in plan.files.items():
        f = d / name
        f.write_text(text)
        f.chmod(0o644)                 # root reads it; the dir itself is 0700
    script = d / "install-root.sh"
    script.write_text(ip.render_root_script(plan, str(cancel)))
    script.chmod(0o600)
    return script, cancel


class Runner:
    def __init__(self, plan: ip.Plan, emit, *, dry_run: bool, script: Path | None = None,
                 cancel_file: Path | None = None, record=None, dry_delay: float = 0.15,
                 installed=None, terminal: bool = False):
        self.plan, self.emit, self.dry = plan, emit, dry_run
        self.script, self.cancel_file = script, cancel_file
        self.record = record            # callable(done_ids:set, before:set, after:set) or None
        self.dry_delay = dry_delay
        self.terminal = terminal
        self.installed = installed or _installed   # () -> set of package names (tests swap it)
        self.root_cmd = (["sudo", "bash"] if terminal
                         else ["pkexec", "/usr/bin/bash"])  # tests run the script with plain bash
        self.env = ip.env_with_project(paths.PROJECT)
        if terminal and not os.environ.get("SUDO_ASKPASS"):
            # The terminal has a tty: sudo asks there, without a graphical
            # dialog. An explicit SUDO_ASKPASS wins (unattended runs).
            self.env.pop("SUDO_ASKPASS", None)
        self.canceled = False
        self._proc: subprocess.Popen | None = None
        self.results: dict[str, str] = {}
        self.missing: list[str] = []
        self.thread: threading.Thread | None = None

    # -- control
    def start(self):
        self.thread = threading.Thread(target=self._run_safe, daemon=True)
        self.thread.start()

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def run(self):
        """Run on this thread (the terminal installer: output is a stream)."""
        self._run_safe()

    def _run_safe(self):
        """_run, but an unexpected error still ends with a "done" event (the
        window would otherwise wait for it forever)."""
        try:
            self._run()
        except Exception as e:  # noqa: BLE001 - reported, never swallowed
            self._log(f"\nshell-hub installer error: {e!r}\n")
            for s in self.plan.steps:
                if self.results.get(s.id) in (None, "start"):
                    self._set(s.id, "fail" if self.results.get(s.id) == "start" else "skip")
            self.emit(("done", {
                "ok": [s for s in self.plan.steps if self.results.get(s.id) == "ok"],
                "failed": [s for s in self.plan.steps if self.results.get(s.id) == "fail"],
                "skipped": [s for s in self.plan.steps if self.results.get(s.id) in ("skip", "manual")],
                "missing": list(self.missing), "canceled": self.canceled, "dry_run": self.dry,
            }))

    def cancel(self):
        self.canceled = True
        if self.cancel_file:
            try:
                self.cancel_file.touch()
            except OSError:
                pass
        p = self._proc
        if p and p.poll() is None and not getattr(p, "_root", False):
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass

    # -- worker
    def _set(self, sid: str, state: str):
        self.results[sid] = state
        self.emit(("state", sid, state))

    def _log(self, text: str):
        self.emit(("log", text))

    def _run(self):
        before: set[str] = set()
        steps = self.plan.steps
        group = [s for s in steps if s.privileged]
        root_done = False
        if not self.dry:
            before = self.installed()
        for s in steps:
            if s.privileged:
                if root_done:
                    continue            # already ran with the others
                root_done = True
                self._run_root(group)
                continue
            self._run_user(s)
        after = self.installed() if not self.dry else set()
        if not self.dry:
            self._report_missing(after)
        done = {k for k, v in self.results.items() if v == "ok"}
        if self.record and not self.dry:
            try:
                self.record(done, before, after)
            except Exception as e:  # never lose the summary over the record
                self._log(f"could not write {ip.installed_record_path()}: {e}\n")
        elif self.record:
            self._log(f"[dry-run] would update {ip.installed_record_path()}\n")
        self.emit(("done", {
            "ok": [s for s in steps if self.results.get(s.id) == "ok"],
            "failed": [s for s in steps if self.results.get(s.id) == "fail"],
            "skipped": [s for s in steps if self.results.get(s.id) in ("skip", "manual", None)],
            "missing": list(self.missing),
            "canceled": self.canceled,
            "dry_run": self.dry,
        }))

    def _report_missing(self, after: set[str]):
        # only the install's own steps ("dnf-remove"/"swap-back:" of an uninstall are not)
        if not any(self.results.get(sid) in ("ok", "fail") for sid in ("dnf", "aur", "quickshell-git")):
            return
        self.missing = ip.missing_after(self.plan, after)
        if self.missing:
            tool = "pacman" if self.plan.distro == distro.ARCH else "dnf"
            self._log(f"\n== Not installed ({len(self.missing)}): {tool} skipped these (not available, or in "
                      f"conflict with what you have):\n{' '.join(self.missing)}\n")

    def _run_user(self, s: ip.Step):
        if self.canceled:
            self._set(s.id, "skip")
            return
        if s.argv is None:
            self._log(f"\n== {s.title}: not automatic. {s.detail}\n")
            self._set(s.id, "manual")
            return
        self._set(s.id, "start")
        self._log(f"\n== {s.title}\n$ {s.shown}\n")
        if self.dry:
            time.sleep(self.dry_delay)
            self._log("[dry-run] not run\n")
            self._set(s.id, "ok")
            return
        try:
            p = subprocess.Popen(s.argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=None if self.terminal else subprocess.DEVNULL,
                                 text=True, errors="replace", bufsize=1,
                                 cwd=str(paths.HOME), start_new_session=not self.terminal,
                                 env=self.env)
        except OSError as e:
            self._log(f"cannot run: {e}\n")
            self._set(s.id, "fail")
            return
        self._proc = p
        with p.stdout:
            for line in p.stdout:
                self._log(line)
        rc = p.wait()
        self._proc = None
        if self.canceled and rc != 0:
            self._log("canceled\n")
            self._set(s.id, "skip")
        else:
            self._set(s.id, "ok" if rc == 0 else "fail")
            if rc:
                self._log(f"exit code {rc}\n")

    def _run_root(self, group: list[ip.Step]):
        if self.canceled:
            for s in group:
                self._set(s.id, "skip")
            return
        argv = [*self.root_cmd, str(self.script)]
        self._log(f"\n== Privileged steps ({len(group)}), one password prompt\n")
        if self.script:
            self._log(f"$ {' '.join(argv)}\n")
        if self.dry:
            for s in group:
                if self.canceled:
                    self._set(s.id, "skip")
                    continue
                self._set(s.id, "start")
                self._log(f"[dry-run] # {s.shown}\n")
                time.sleep(self.dry_delay)
                self._set(s.id, "ok")
            return
        if not self.script:
            self._log("no root script was written; the privileged steps did not run\n")
            for s in group:
                self._set(s.id, "fail")
            return
        try:
            p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=None if self.terminal else subprocess.DEVNULL,
                                 text=True, errors="replace", bufsize=1)
        except OSError as e:
            name = "sudo" if self.terminal else "pkexec"
            self._log(f"cannot run {name}: {e}\n")
            for s in group:
                self._set(s.id, "fail")
            return
        p._root = True
        self._proc = p
        ids = {s.id for s in group}
        with p.stdout:
            for line in p.stdout:
                m = ip.split_mark(line.rstrip("\n"))
                if m and m[1][0] in ids:
                    if m[0]:
                        self._log(m[0] + "\n")
                    self._set(m[1][0], {"start": "start", "ok": "ok", "fail": "fail"}.get(m[1][1], "skip"))
                else:
                    self._log(line)
        rc = p.wait()
        self._proc = None
        if rc in (126, 127):
            self._log("Authorization was refused or canceled (or no polkit agent is running); "
                      "the privileged steps did not run.\n")
        elif rc:
            self._log(f"the root script stopped with exit code {rc}\n")
        for s in group:
            if self.results.get(s.id) in (None, "start"):
                self._set(s.id, "skip" if self.canceled and self.results.get(s.id) is None else "fail")


def _installed() -> set[str]:
    try:
        from .. import deps
        return deps.installed()
    except Exception:
        return set()
