"""Process matching and stopping (shellhub/procs.py), the daemon fallback
bookkeeping in switch.ensure_daemons, and the recipes' stop patterns."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from shellhub import paths, procs


class MatchTest(unittest.TestCase):
    def m(self, pat, argv):
        return procs.matches(pat, argv)

    def test_program_and_args(self):
        self.assertTrue(self.m("qs -c ii", ["qs", "-c", "ii"]))
        self.assertTrue(self.m("qs -c ii", ["/usr/bin/qs", "-c", "ii", "-n"]))
        self.assertFalse(self.m("qs -c ii", ["qs", "-c", "iii2"]) and False)

    def test_name_shorthand(self):
        self.assertTrue(self.m("^noctalia$", ["noctalia"]))
        self.assertTrue(self.m("^noctalia$", ["/usr/bin/noctalia"]))
        self.assertFalse(self.m("^noctalia$", ["noctalia-greeter"]))
        self.assertFalse(self.m("^noctalia$", ["foo", "noctalia"]))

    def test_mention_in_arguments_is_not_a_match(self):
        self.assertFalse(self.m("qs -c ii", ["grep", "-r", "qs -c ii", "."]))
        self.assertFalse(self.m("qs -c ii", ["kitty", "-e", "qs", "-c", "ii"]))
        self.assertFalse(self.m("quickshell/qs-hyprview",
                                ["qs", "-p", "/home/u/.config/quickshell/qs-hyprview"]))
        self.assertTrue(self.m("^qs .*quickshell/qs-hyprview",
                               ["qs", "--log-rules", "x=false", "-p", "/home/u/.config/quickshell/qs-hyprview"]))

    def test_inline_code_never_matches(self):
        self.assertFalse(self.m("qs -c ancient", ["bash", "-c", "qs -c ancient; sleep 1"]))
        self.assertFalse(self.m("qs -c ancient", ["/usr/bin/zsh", "-lc", "qs -c ancient"]))
        self.assertFalse(self.m("main.py", ["python3", "-c", "import main.py"]))
        self.assertFalse(self.m("x", ["node", "-e", "x"]))

    def test_scripts_are_the_program(self):
        argv = ["bash", "/home/u/.config/hypr/scripts/LuaConfigWatch.sh"]
        self.assertTrue(self.m("hypr/scripts/LuaConfigWatch.sh", argv))
        self.assertTrue(self.m("Ax-Shell/main.py", ["python3", "-u", "/home/u/.config/Ax-Shell/main.py"]))
        self.assertTrue(self.m("scripts/bar.lua", ["lua", "/h/.config/hypr/config/scripts/bar.lua"]))
        self.assertTrue(self.m("^mod$", ["python3", "-m", "mod"]))

    def test_wl_paste_watchers(self):
        argv = ["wl-paste", "--type", "text", "--watch", "bash", "-c",
                "cliphist store && qs -c ii ipc call cliphistService update"]
        self.assertTrue(self.m("^wl-paste --type (text|image) --watch bash -c cliphist store", argv))
        # the old pattern expected a quote that isn't in argv
        self.assertFalse(self.m("wl-paste --type (text|image) --watch bash -c .cliphist store", argv))

    def test_bad_pattern_matches_nothing_instead_of_raising(self):
        self.assertFalse(self.m("(", ["("]))
        self.assertEqual(procs.find(["(", "[x"], {1: procs.Proc(1, 0, ["x"])}, set()), {})


class DescendantsTest(unittest.TestCase):
    """with_descendants: a supervisor's helpers go with it, but an app with a
    window opened from the bar (and what runs in it) is the user's."""

    def setUp(self):
        P = procs.Proc
        self.t = {10: P(10, 1, ["waybar"], children=[11, 12]),
                  11: P(11, 10, ["bash", "/x/weather.sh"], children=[13]),
                  12: P(12, 10, ["kitty"], children=[14]),
                  13: P(13, 11, ["sleep", "60"]),
                  14: P(14, 12, ["nvim", "notes.md"])}

    def test_window_subtree_is_spared(self):
        self.assertEqual(sorted(procs.with_descendants([10], self.t, set())), [10, 11, 12, 13, 14])
        self.assertEqual(sorted(procs.with_descendants([10], self.t, set(), {12})), [10, 11, 13])

    def test_matched_process_with_a_window_is_still_stopped(self):
        self.assertIn(12, procs.with_descendants([10, 12], self.t, set(), {12}))


class StopTest(unittest.TestCase):
    """Real processes in a temp dir: targets die, bystanders live."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        d = Path(self.td.name)
        self.target = d / "shellhub-test-target.sh"
        self.target.write_text("#!/bin/bash\nsleep 300 &\nwait\n")
        self.stubborn = d / "shellhub-test-stubborn.sh"
        self.stubborn.write_text("#!/bin/bash\ntrap '' TERM\nwhile :; do sleep 0.1; done\n")
        for f in (self.target, self.stubborn):
            f.chmod(0o755)
        self.procs = []
        self.windows = set()
        mock.patch.object(procs, "window_pids", side_effect=lambda: set(self.windows)).start()

    def spawn(self, *argv):
        p = subprocess.Popen(list(argv), start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def tearDown(self):
        mock.patch.stopall()
        for p in self.procs:
            try:
                os.killpg(p.pid, 9)
            except OSError:
                pass
            p.wait()
        self.td.cleanup()

    def test_stop_targets_children_and_spares_bystanders(self):
        t = self.spawn(str(self.target))
        by = self.spawn("bash", "-c", f"sleep 300 # {self.target.name}")
        time.sleep(0.3)
        kids = procs.table()[t.pid].children
        self.assertTrue(kids, "target should have a sleep child")
        out = procs.stop([self.target.name], log=lambda *_: None)
        self.assertIn(t.pid, out)
        self.assertTrue(all(k in out for k in kids))
        self.assertIsNotNone(t.wait(timeout=2))
        self.assertIsNone(by.poll(), "an inline shell that mentions the name must live")

    def test_child_with_a_window_survives(self):
        t = self.spawn(str(self.target))
        time.sleep(0.3)
        kid = procs.table()[t.pid].children[0]
        self.windows = {kid}                      # say the child has a window open
        out = procs.stop([self.target.name], log=lambda *_: None)
        self.assertIn(t.pid, out)
        self.assertNotIn(kid, out)
        t.wait(timeout=2)
        os.kill(kid, 0)                           # still alive (raises if not)

    def test_dry_run_kills_nothing(self):
        t = self.spawn(str(self.target))
        time.sleep(0.3)
        self.assertIn(t.pid, procs.stop([self.target.name], dry=True, log=lambda *_: None))
        self.assertIsNone(t.poll())

    def test_sigkill_after_timeout(self):
        s = self.spawn(str(self.stubborn))
        time.sleep(0.3)
        t0 = time.monotonic()
        procs.stop([self.stubborn.name], timeout=0.5, log=lambda *_: None)
        self.assertIsNotNone(s.wait(timeout=2))
        self.assertLess(time.monotonic() - t0, 3)

    def test_never_this_process_or_its_parents(self):
        me = Path(sys.argv[0]).name or "python"
        self.assertNotIn(os.getpid(), procs.stop([me], dry=True, log=lambda *_: None))


class DaemonBookkeepingTest(unittest.TestCase):
    """A fallback that was already running (a systemd unit) is not recorded
    as ours, so a later profile that provides the daemon won't kill it."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        home = Path(self.td.name)
        self.p = mock.patch.multiple(paths, ROOT=home, STATE=home / "state.json",
                                     SETTINGS=home / "settings.toml", LOG=home / "log")
        self.p.start()
        from shellhub import switch
        self.sw = switch
        fb = {"polkit": {"start": "agent", "match": "^agent$"}}
        mock.patch.object(switch, "fallbacks", return_value=fb).start()
        mock.patch.object(switch, "DAEMONS", ("polkit",)).start()
        self.execs = []
        mock.patch.object(switch, "hypr_exec", side_effect=lambda c, d=False: self.execs.append(c)).start()
        self.killed = []
        mock.patch.object(switch, "pkill", side_effect=lambda p, d=False: self.killed.append(p)).start()

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def recipe(self, provides):
        r = mock.Mock()
        r.provides.side_effect = lambda d: provides
        return r

    def test_already_running_is_not_ours(self):
        with mock.patch.object(self.sw, "running", return_value=True):
            self.assertEqual(self.sw.ensure_daemons(self.recipe(False)), {})
        self.sw.write_state({"fallbacks": {}})
        self.sw.ensure_daemons(self.recipe(True))
        self.assertEqual(self.killed, [])

    def test_started_is_ours_and_stopped_later(self):
        with mock.patch.object(self.sw, "running", return_value=False):
            started = self.sw.ensure_daemons(self.recipe(False))
        self.assertEqual(started, {"polkit": "agent"})
        self.sw.write_state({"fallbacks": started})
        with mock.patch.object(self.sw, "running", return_value=True):
            self.assertEqual(self.sw.ensure_daemons(self.recipe(False)), {"polkit": "agent"})
            self.sw.ensure_daemons(self.recipe(True))
        self.assertEqual(self.killed, ["^agent$"])


class RecipePatternsTest(unittest.TestCase):
    def test_every_start_command_is_stopped(self):
        tool = Path(__file__).resolve().parent.parent / "tools" / "check_stop_patterns.py"
        r = subprocess.run([sys.executable, str(tool)], capture_output=True, text=True,
                           env={**os.environ, "PYTHONPATH": str(tool.parent.parent)})
        bad = [l for l in r.stdout.splitlines() if "LEAK" in l or "WRAPPER" in l]
        self.assertEqual(bad, [], r.stdout[-3000:])


class ServiceUnitTest(unittest.TestCase):
    """service_unit: a process that is the main process of its own app
    service gets its unit stopped (Restart= would bring it back)."""

    def _unit(self, cgroup, main_pid="4242"):
        show = mock.Mock(stdout=main_pid + "\n")
        with mock.patch("builtins.open", mock.mock_open(read_data=cgroup)), \
             mock.patch("subprocess.run", return_value=show) as run:
            return procs.service_unit(4242), run

    def test_transient_app_service_main_process(self):
        u, run = self._unit("0::/user.slice/user-1000.slice/user@1000.service/app.slice/"
                            "app-graphical.slice/hyde-Hyprland-bar.service\n")
        self.assertEqual(u, "hyde-Hyprland-bar.service")
        self.assertEqual(run.call_args[0][0][-1], "hyde-Hyprland-bar.service")

    def test_helper_inside_a_unit_is_not_its_main_process(self):
        u, _ = self._unit("0::/user.slice/user-1000.slice/user@1000.service/app.slice/x.service\n", "1")
        self.assertIsNone(u)

    def test_scopes_and_the_session_service_are_left(self):
        for cg in ("0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-kitty-1.scope\n",
                   "0::/user.slice/user-1000.slice/user@1000.service/session.slice/"
                   "wayland-wm@hyprland.desktop.service\n"):
            u, run = self._unit(cg)
            self.assertIsNone(u)
            run.assert_not_called()

    def test_stop_units_dry_only_logs(self):
        lines = []
        with mock.patch("subprocess.run") as run:
            procs.stop_units(["a.service"], dry=True, log=lines.append)
        run.assert_not_called()
        self.assertIn("(dry) stop unit a.service", lines[0])


if __name__ == "__main__":
    unittest.main()
