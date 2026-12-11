"""Plan-building logic of the GUI installer (no GTK, no root, no real dnf).

Run from the checkout: PYTHONPATH=$PWD python3 tests/test_installer_plan.py
"""
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("SHELLHUB_DISTRO", "fedora")   # this file tests the Fedora plan

from shellhub import deps, installer_plan as ip, paths, recipe  # noqa: E402

RECIPES = {
    "caelestia": """
        name = "Caelestia"
        group = "shell"
        upstream = "caelestia-dots/shell"
        license = "GPL-3.0"
        toolkit = "quickshell"
        status = "staged"
        description = "Material shell"
        [[files]]
        from = "x"
        to = "quickshell/caelestia"
        [deps]
        dnf = ["quickshell-git", "fish", "already-here", "sddm", "readex-pro-fonts"]
        copr = [{ repo = "celestelove/caelestia", packages = ["caelestia-shell"] },
                { repo = "celestelove/libcava", packages = ["libcava"] },
                { repo = "errornointernet/quickshell", packages = ["quickshell-git"] },
                { repo = "evil/hyprland", packages = ["hyprland"] },
                { repo = "alternateved/eza,", packages = ["eza"] }]
        local = [{ name = "beat_detector", method = "cmake", url = "https://example.com/bd.git" }]
        flatpak = ["org.example.App"]
    """,
    "midnight": """
        name = "Midnight"
        group = "shell"
        parent = "caelestia"
        upstream = "x/midnight"
        [[files]]
        from = "x"
        to = "quickshell/midnight"
        [deps]
        dnf = ["fish", "cava", "quickshell"]
        local = [{ name = "tool", method = "cargo", url = "https://github.com/a/tool" }]
    """,
    "midnight-fork": """
        name = "Midnight fork"
        group = "rice"
        parent = "midnight"
        upstream = "y/mf"
        [hypr]
        from = "hypr"
        format = "lua"
    """,
    "stable": """
        name = "Stable"
        group = "shell"
        upstream = "s/stable"
        [[files]]
        from = "x"
        to = "quickshell/stable"
        [deps]
        dnf = ["quickshell", "jq"]
        copr = [{ repo = "errornointernet/quickshell", packages = ["quickshell"] }]
    """,
    "caelestia-hud": """
        name = "HUD"
        group = "addon"
        parent = "caelestia"
        upstream = "z/hud"
        [deps]
        local = [{ name = "weird", method = "zig", url = "u" }]
    """,
    "greeter": """
        name = "Greeter"
        group = "addon"
        parent = "caelestia"
        upstream = "g/greeter"
        [addon]
        system = true
        [app]
        install = "copr:x/y:greeter"
        [[files]]
        from = "x"
        to = "greeter"
    """,
    "localsend": """
        name = "LocalSend"
        group = "app"
        [deps]
        flatpak = ["org.localsend.localsend_app"]
    """,
    "mine": """
        name = "Mine"
        group = "profile"
        adopt = ["hypr"]
    """,
    "ref": """
        group = "reference"
    """,
}

POLICY = ip.Policy(
    coprs={"celestelove/caelestia": ["caelestia-*"], "celestelove/libcava": ["libcava*", "sndio"],
           "errornointernet/quickshell": ["quickshell", "quickshell-git", "cpptrace*"],
           "ririko66z/dots-hyprland": ["google-readex-pro-*"]},
    quickshell_repo="errornointernet/quickshell",
    rename={"readex-pro-fonts": ["google-readex-pro-fonts"]},
    skip={"sddm": "display manager"},
    keep=["hyprland*", "quickshell*", "noctalia"],
)
QS_ID = "copr:copr.fedorainfracloud.org:errornointernet:quickshell"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.rdir = self.dir / "recipes"
        self.rdir.mkdir()
        for rid, body in RECIPES.items():
            (self.rdir / f"{rid}.toml").write_text(textwrap.dedent(body))
        self._old = paths.RECIPES
        paths.RECIPES = self.rdir
        self.recs = {r.id: r for r in recipe.all_recipes()}
        self.home = self.dir / "home"

    def tearDown(self):
        paths.RECIPES = self._old
        self.tmp.cleanup()

    def plan(self, ids, extras=(), **kw):
        kw.setdefault("home", self.home)
        kw.setdefault("cache", self.dir / "cache")
        kw.setdefault("project", self.dir / "proj")
        kw.setdefault("policy", POLICY)
        return ip.build_plan([self.recs[i] for i in ids], list(extras), **kw)

    @staticmethod
    def step(p, sid):
        return next((s for s in p.steps if s.id == sid), None)


class CatalogTest(Base):
    def test_groups_and_nesting(self):
        c = ip.catalog(list(self.recs.values()))
        self.assertEqual(set(c["switchable"]), {"shell", "profile"})
        shells = c["switchable"]["shell"]
        self.assertEqual([e.id for e in shells], ["caelestia", "stable"])
        # fork of a fork is flattened under the top ancestor, even across groups
        self.assertEqual([x.id for x in shells[0].children], ["midnight", "midnight-fork"])
        self.assertEqual([r.id for r in c["addons"]["caelestia"]], ["greeter", "caelestia-hud"])
        self.assertEqual([r.id for r in c["apps"]], ["localsend"])
        all_ids = {e.id for g in c["switchable"].values() for e in g}
        self.assertNotIn("ref", all_ids)

    def test_orphan_fork_is_top_level(self):
        c = ip.catalog([self.recs["midnight"]])
        self.assertEqual([e.id for e in c["switchable"]["shell"]], ["midnight"])

    def test_parent_cycle_terminates(self):
        (self.rdir / "a.toml").write_text('group="shell"\nparent="b"\n')
        (self.rdir / "b.toml").write_text('group="shell"\nparent="a"\n')
        c = ip.catalog([recipe.load("a"), recipe.load("b")])
        self.assertEqual(sum(1 + len(e.children) for e in c["switchable"]["shell"]), 2)

    def test_search_status_screens(self):
        r = self.recs["caelestia"]
        self.assertTrue(ip.matches(r, "material quick"))
        self.assertFalse(ip.matches(r, "hyprpanel"))
        self.assertTrue(ip.matches(r, "  "))
        self.assertEqual(ip.status(r), "staged")
        self.assertEqual(ip.status(self.recs["midnight"]), "draft")
        self.assertIsNone(ip.screenshot("caelestia"))
        (self.rdir / "screens").mkdir()
        (self.rdir / "screens" / "caelestia.png").write_bytes(b"x")
        self.assertEqual(ip.screenshot("caelestia").name, "caelestia.png")


class PolicyTest(Base):
    def test_project_policy_file(self):
        pol = ip.load_policy()
        # the nine COPRs of tools/install-deps.sh, with the same includepkgs
        src = (paths.PROJECT / "tools" / "install-deps.sh").read_text()
        for line in src.splitlines():
            line = line.strip()
            if line.startswith("[") and "]=" in line and "/" in line.split("]")[0]:
                repo = line[1:line.index("]")]
                pk = line.split("=", 1)[1].strip('"').split(",")
                self.assertEqual(pol.coprs.get(repo), pk, repo)
        self.assertEqual(pol.quickshell_repo, "errornointernet/quickshell")
        self.assertIn("quickshell-git", pol.coprs[pol.quickshell_repo])
        self.assertIn("google-readex-pro-fonts", pol.rename["readex-pro-fonts"])
        self.assertIn("sddm", pol.skip)
        for core in ("hyprland", "quickshell", "quickshell-git", "noctalia"):
            self.assertTrue(ip._match(core, pol.keep), core)

    def test_empty_policy_enables_no_copr(self):
        p = self.plan(["caelestia"], policy=ip.Policy())
        self.assertEqual([s for s in p.steps if s.kind == "copr"], [])
        self.assertEqual(p.coprs, [])


class PlanTest(Base):
    def test_order_and_grouping(self):
        p = self.plan(["caelestia", "midnight"], have={"already-here", "quickshell"})
        kinds = [s.kind for s in p.steps]
        # privileged steps are contiguous so one pkexec covers them
        priv = [i for i, s in enumerate(p.steps) if s.privileged]
        self.assertEqual(priv, list(range(priv[0], priv[-1] + 1)))
        self.assertEqual(kinds[-1], "setup")
        order = ["copr", "dnf", "quickshell", "local", "flatpak", "stage", "setup"]
        idx = [kinds.index(k) for k in order]
        self.assertEqual(idx, sorted(idx), kinds)
        self.assertFalse(self.step(p, "setup").privileged)       # setup runs as the user
        self.assertTrue(all(not s.privileged for s in p.steps if s.kind in ("local", "flatpak", "stage")))
        self.assertEqual(p.profiles, ["caelestia", "midnight"])

    def test_gpu_is_saved_before_staging(self):
        p = self.plan(["caelestia", "midnight"], have={"quickshell"}, gpu="amd")
        kinds = [s.kind for s in p.steps]
        self.assertLess(kinds.index("gpu"), kinds.index("stage"))
        g = self.step(p, "gpu")
        self.assertFalse(g.privileged)
        self.assertEqual(g.argv[-2:], ["gpu", "amd"])
        self.assertEqual(g.title, "Graphics card: AMD")
        self.assertNotIn("gpu", [s.kind for s in self.plan(["midnight"]).steps])   # not chosen: no step

    def test_packages_dedupe_rename_skip(self):
        p = self.plan(["caelestia", "midnight"], have={"already-here"})
        self.assertNotIn("already-here", p.packages)
        self.assertNotIn("sddm", p.packages)
        self.assertEqual(p.left_out, {"sddm": "display manager"})
        self.assertIn("google-readex-pro-fonts", p.packages)
        self.assertNotIn("readex-pro-fonts", p.packages)
        self.assertEqual(p.renamed, {"readex-pro-fonts": ["google-readex-pro-fonts"]})
        dnf = self.step(p, "dnf")
        self.assertEqual(dnf.argv[:5], ["dnf", "install", "-y", "--skip-unavailable", "--skip-broken"])
        self.assertEqual(dnf.argv[5 + len(p.excludes):], p.packages)

    def test_only_allowlisted_new_coprs_limited_with_policy_list(self):
        p = self.plan(["caelestia"], have={"quickshell"})
        self.assertEqual(p.coprs, ["celestelove/caelestia", "celestelove/libcava", "errornointernet/quickshell",
                                   "ririko66z/dots-hyprland"])
        cael = self.step(p, "copr:celestelove/caelestia")
        self.assertEqual(cael.argv[:4], ["bash", "-c", ip.COPR_ENABLE_SH, "shellhub-copr"])
        self.assertEqual(cael.argv[4:8], ["celestelove/caelestia",
                                          "/etc/yum.repos.d/_copr:copr.fedorainfracloud.org:celestelove:caelestia.repo",
                                          "copr:copr.fedorainfracloud.org:celestelove:caelestia", "caelestia-*"])
        self.assertIn("celestelove/libcava=libcava*,sndio", cael.argv[8:])    # for its coprdep repos
        ignored = dict(p.ignored_coprs)
        self.assertIn("evil/hyprland", ignored)
        self.assertIn("alternateved/eza,", ignored)                         # malformed recipe entry
        self.assertFalse([s for s in p.steps if "evil" in s.id or "eza" in s.id])

    def test_enabled_coprs_are_not_touched(self):
        p = self.plan(["caelestia"], have={"quickshell"},
                      copr_enabled={"celestelove/caelestia", "errornointernet/quickshell"})
        self.assertNotIn("copr:celestelove/caelestia", [s.id for s in p.steps])
        self.assertNotIn("celestelove/caelestia", p.coprs)
        self.assertNotIn("celestelove/caelestia", dict(p.ignored_coprs))

    def test_present_but_disabled_copr_left_alone(self):
        p = self.plan(["caelestia"], have={"quickshell"}, copr_present={"celestelove/libcava"})
        self.assertNotIn("celestelove/libcava", p.coprs)
        self.assertIn("disabled", dict(p.ignored_coprs)["celestelove/libcava"])

    def test_unneeded_allowlisted_copr_not_enabled(self):
        p = self.plan(["caelestia"], have={"quickshell", "caelestia-shell"})
        self.assertNotIn("celestelove/caelestia", p.coprs)

    # --- quickshell / quickshell-git (both ship /usr/bin/qs)
    def test_swap_when_stable_installed_and_git_needed(self):
        p = self.plan(["caelestia", "midnight"], have={"quickshell"}, qs_from_repo=QS_ID)
        qs = self.step(p, "quickshell-git")
        self.assertEqual(qs.argv, ["dnf", "swap", "-y", f"--from-repo={QS_ID}", "quickshell", "quickshell-git"])
        self.assertTrue(qs.privileged)
        self.assertNotIn("quickshell", p.packages)                  # never ask for both
        self.assertNotIn("quickshell-git", p.packages)
        dnf = self.step(p, "dnf")
        self.assertIn("--exclude=quickshell", dnf.argv)
        self.assertIn("--exclude=quickshell-git", dnf.argv)
        self.assertEqual(p.quickshell["had_repo"], QS_ID)

    def test_install_git_on_its_own_when_nothing_installed(self):
        p = self.plan(["caelestia"], copr_enabled={"errornointernet/quickshell"})
        qs = self.step(p, "quickshell-git")
        self.assertEqual(qs.argv, ["dnf", "install", "-y", f"--from-repo={QS_ID}", "quickshell-git"])
        self.assertNotIn("quickshell-git", p.packages)

    def test_git_installed_drops_stable(self):
        p = self.plan(["stable"], have={"quickshell-git"})
        self.assertIsNone(self.step(p, "quickshell-git"))
        self.assertNotIn("quickshell", p.packages)
        self.assertEqual(p.excludes, ["quickshell"])
        self.assertNotIn("errornointernet/quickshell", p.coprs)

    def test_stable_only(self):
        p = self.plan(["stable"])
        self.assertIsNone(self.step(p, "quickshell-git"))
        self.assertIn("quickshell", p.packages)
        self.assertEqual(p.excludes, ["quickshell-git"])
        self.assertEqual(p.coprs, ["errornointernet/quickshell"])

    def test_git_already_there_nothing_to_swap(self):
        p = self.plan(["caelestia", "midnight"], have={"quickshell-git"})
        self.assertIsNone(self.step(p, "quickshell-git"))
        self.assertFalse({"quickshell", "quickshell-git"} & set(p.packages))

    # --- user-level parts
    def test_flatpaks_skip_installed_and_add_remote(self):
        p = self.plan(["caelestia", "localsend"], have_flatpaks={"org.example.App"})
        self.assertEqual(p.flatpaks, ["org.localsend.localsend_app"])
        self.assertIsNotNone(self.step(p, "flathub-remote"))
        extra = {"id": "flathub", "user": [["flatpak", "remote-add", "--user", "--if-not-exists", "flathub", "u"]]}
        p = self.plan(["localsend"], [extra])
        self.assertIsNone(self.step(p, "flathub-remote"))
        self.assertTrue(all(not s.privileged for s in p.steps if s.kind == "flatpak"))
        p = self.plan(["localsend"], have_flatpaks={"org.localsend.localsend_app"})
        self.assertEqual([s for s in p.steps if s.kind == "flatpak"], [])

    def test_adopted_apps_and_system_addons_not_staged(self):
        p = self.plan(["mine", "localsend", "caelestia-hud", "greeter"])
        self.assertEqual(p.profiles, [])                  # hud has no files, greeter is system-wide
        manual = [s.id for s in p.steps if s.argv is None]
        self.assertEqual(sorted(manual), ["local:weird", "manual:greeter"])
        self.assertNotIn("stage:greeter", [s.id for s in p.steps])

    def test_local_builds_go_to_dot_local(self):
        h, c = self.home, self.dir / "cache"
        self.assertEqual(ip.local_build_argv({"name": "t", "method": "cargo", "url": "https://g/t"}, h, c),
                         ["cargo", "install", "--locked", "--root", str(h / ".local"), "--git", "https://g/t"])
        self.assertEqual(ip.local_build_argv({"name": "p", "method": "pip"}, h, c)[-1], "p")
        self.assertEqual(ip.local_build_argv({"name": "p", "method": "pip", "url": "https://g/p"}, h, c)[-1],
                         "git+https://g/p")
        go = ip.local_build_argv({"name": "g", "method": "go", "url": "https://github.com/a/b"}, h, c)
        self.assertEqual(go, ["env", f"GOBIN={h}/.local/bin", "go", "install", "github.com/a/b@latest"])
        npm = ip.local_build_argv({"name": "n", "method": "npm"}, h, c)
        self.assertIn("--prefix", npm)
        cm = ip.local_build_argv({"name": "b d", "method": "cmake", "url": "https://x/y.git"}, h, c)
        self.assertIn(f"-DCMAKE_INSTALL_PREFIX={h}/.local", cm[2])
        self.assertIn("git -C", cm[2])          # re-run pulls instead of failing
        self.assertIn('--parallel "$(nproc)"', cm[2])
        self.assertIsNone(ip.local_build_argv({"name": "c", "method": "cmake"}, h, c))
        cmd = ip.local_build_argv({"name": "c", "method": "x", "cmd": "make"}, h, c)
        self.assertEqual(cmd[:2], ["bash", "-c"])
        self.assertTrue(cmd[2].endswith(f"cd {c / 'build' / 'c'}; make"))
        for bad in ("sudo make install", "make && sudo cp x /usr", "pkexec true", "su -c x"):
            self.assertIsNone(ip.local_build_argv({"name": "c", "cmd": bad}, h, c), bad)
        # free-form notes (every current recipe) are never run
        self.assertIsNone(ip.local_build_argv({"name": "x", "method": "cargo install foo --root ~/.local"}, h, c))

    def test_cmake_build_runs_in_cache(self):
        """The generated cmake command, run against a local git repo."""
        if subprocess.run(["which", "cmake"], capture_output=True).returncode:
            self.skipTest("no cmake")
        src = self.dir / "src"
        src.mkdir()
        (src / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.10)\nproject(t NONE)\n"
                                            "install(FILES CMakeLists.txt DESTINATION share/t)\n")
        g = lambda *a: subprocess.run(["git", "-C", str(src), *a], capture_output=True, check=True)
        g("init", "-q")
        g("-c", "user.email=a@b", "-c", "user.name=t", "add", ".")
        g("-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", "x")
        argv = ip.local_build_argv({"name": "t", "method": "cmake", "url": str(src)}, self.home, self.dir / "cache")
        for _ in range(2):                  # twice: the second run pulls and rebuilds
            r = subprocess.run(argv, capture_output=True, text=True, cwd=self.dir)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.home / ".local" / "share" / "t" / "CMakeLists.txt").is_file())

    def test_extras_file(self):
        extras = ip.load_extras()
        ids = {e["id"] for e in extras}
        self.assertTrue({"hyprland", "fonts"} <= ids)
        byid = {e["id"]: e for e in extras}
        p = self.plan([], [byid["backup"], byid["rpmfusion"], byid["fonts"]])
        self.assertEqual(p.steps[0].kind, "extra")
        self.assertFalse(p.steps[0].privileged)
        self.assertIn("jetbrains-mono-fonts", p.packages)
        self.assertTrue(next(s for s in p.steps if s.id.startswith("root:rpmfusion")).privileged)
        tweaks = byid["dnf-tweaks"]["root"]
        self.assertEqual(tweaks[0][:3], ["dnf", "config-manager", "setopt"])   # no hand edit of dnf.conf

    def test_hyprland_extra_does_not_replace_an_enabled_hyprland_copr(self):
        hypr = next(e for e in ip.load_extras() if e["id"] == "hyprland")
        pol = ip.load_policy()
        p = self.plan([], [hypr], policy=pol, copr_enabled={"sdegler/hyprland"},
                      have={"hyprland", "hypridle", "hyprlock", "hyprpolkitagent", "hyprland-guiutils"})
        self.assertEqual(p.coprs, [])
        self.assertEqual(p.ignored_coprs, [])
        # fresh system: sdegler is enabled, limited to the Hyprland stack (not the whole COPR)
        p = self.plan([], [hypr], policy=pol)
        step = self.step(p, "copr:sdegler/hyprland")
        self.assertIn("hypr*", step.argv[7])
        self.assertNotIn("erikreider/SwayNotificationCenter", p.coprs)

    def test_commands_text(self):
        t = ip.commands_text(self.plan(["caelestia", "caelestia-hud"], have={"quickshell"}))
        self.assertIn("sudo dnf swap -y", t)
        self.assertIn("sudo dnf install -y --skip-unavailable --skip-broken", t)
        self.assertIn("flatpak install -y --user", t)
        self.assertIn("# manual: Build weird", t)
        self.assertNotIn("sudo flatpak", t)
        self.assertNotIn("sudo /", t)                            # stage/setup never as root
        shlex.split(t, comments=True)                            # balanced quoting throughout
        r = subprocess.run(["bash", "-n"], input=t, text=True)   # and valid shell
        self.assertEqual(r.returncode, 0)


# ------------------------------------------------------------ root script

def fake_dnf(bindir: Path, log: Path, *, fail_on: str = "", deps_for_enable: str = ""):
    """A `dnf` that logs its argv; `copr enable` writes the repo file named in
    $FAKE_REPO_FILE (with the given coprdep sections)."""
    bindir.mkdir(parents=True, exist_ok=True)
    f = bindir / "dnf"
    f.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env bash
        echo "$*" >> {shlex.quote(str(log))}
        case "$*" in *{fail_on or '@@never@@'}*) echo "boom" >&2; exit 1;; esac
        if [ "$1 $2" = "copr enable" ]; then
          printf '[copr:copr.fedorainfracloud.org:o:p]\\nbaseurl=https://x/results/o/p/fedora-$releasever-$basearch/\\n' > "$FAKE_REPO_FILE"
          printf '%b' {shlex.quote(deps_for_enable)} >> "$FAKE_REPO_FILE"
        fi
        exit 0
        """))
    f.chmod(f.stat().st_mode | stat.S_IEXEC)


class RootScriptTest(Base):
    def run_sh(self, argv, env_extra):
        env = dict(os.environ, **env_extra)
        return subprocess.run(argv, capture_output=True, text=True, env=env)

    def test_copr_step_limits_repo_and_coprdeps(self):
        log, repo_file = self.dir / "log", self.dir / "o-p.repo"
        dep = ("[coprdep:https_download_copr_fedorainfracloud_org_results_celestelove_libcava_fedora_releasever_basearch]\\n"
               "baseurl=https://download.copr.fedorainfracloud.org/results/celestelove/libcava/fedora-$releasever-$basearch/\\n"
               "enabled=1\\n"
               "gpgcheck=0\\n"
               "[coprdep:copr.fedorainfracloud.org:someone:else]\\n"
               "baseurl=https://download.copr.fedorainfracloud.org/results/someone/else/fedora-$releasever-$basearch/\\n"
               # on the list by name, but not hosted on COPR: turned off
               "[coprdep:http_evil_example_results_celestelove_libcava]\\n"
               "baseurl=http://evil.example/results/celestelove/libcava/fedora/\\n")
        fake_dnf(self.dir / "bin", log, deps_for_enable=dep)
        argv = ["bash", "-c", ip.COPR_ENABLE_SH, "shellhub-copr", "o/p", str(repo_file),
                "copr:copr.fedorainfracloud.org:o:p", "a,b*", "celestelove/libcava=libcava*,sndio", "x/y=z"]
        r = self.run_sh(argv, {"PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}", "FAKE_REPO_FILE": str(repo_file)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = log.read_text().splitlines()
        self.assertEqual(calls, [
            "copr enable -y o/p",
            "config-manager setopt copr:copr.fedorainfracloud.org:o:p.includepkgs=a,b*",
            # a coprdep that stays on is limited AND signature-checked with its COPR's key
            # (`dnf copr enable` writes coprdep repos with gpgcheck=0)
            "config-manager setopt coprdep:https_download_copr_fedorainfracloud_org_results_celestelove_libcava"
            "_fedora_releasever_basearch.includepkgs=libcava*,sndio "
            "coprdep:https_download_copr_fedorainfracloud_org_results_celestelove_libcava_fedora_releasever_basearch"
            ".gpgcheck=1 "
            "coprdep:https_download_copr_fedorainfracloud_org_results_celestelove_libcava_fedora_releasever_basearch"
            ".gpgkey=https://download.copr.fedorainfracloud.org/results/celestelove/libcava/pubkey.gpg",
            "config-manager setopt coprdep:copr.fedorainfracloud.org:someone:else.enabled=0",
            "config-manager setopt coprdep:http_evil_example_results_celestelove_libcava.enabled=0",
        ])

    def test_copr_step_removes_repo_if_it_cannot_be_limited(self):
        log, repo_file = self.dir / "log", self.dir / "o-p.repo"
        fake_dnf(self.dir / "bin", log, fail_on="includepkgs")
        argv = ["bash", "-c", ip.COPR_ENABLE_SH, "shellhub-copr", "o/p", str(repo_file), "id", "a"]
        r = self.run_sh(argv, {"PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}", "FAKE_REPO_FILE": str(repo_file)})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(log.read_text().splitlines()[-1], "copr remove -y o/p")

    def test_copr_remove_step(self):
        log, repo_file = self.dir / "log", self.dir / "o-p.repo"
        fake_dnf(self.dir / "bin", log)
        repo_file.write_text("[copr:copr.fedorainfracloud.org:o:p]\nenabled=1\n[coprdep:dep:x]\nenabled=1\n")
        env = {"PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}"}
        argv = ["bash", "-c", ip.COPR_REMOVE_SH, "shellhub-copr", "o/p", str(repo_file)]
        self.assertEqual(self.run_sh(argv, env).returncode, 0)
        calls = log.read_text().splitlines()
        self.assertIn("config-manager unsetopt copr:copr.fedorainfracloud.org:o:p.includepkgs", calls)
        self.assertIn("config-manager unsetopt coprdep:dep:x.enabled", calls)
        self.assertEqual(calls[-1], "copr remove -y o/p")
        repo_file.unlink()                  # already gone: nothing to do, not a failure
        log.write_text("")
        r = self.run_sh(argv, env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(log.read_text(), "")

    def test_root_script_is_valid_bash_and_marks_steps(self):
        p = self.plan(["caelestia", "midnight"], have={"quickshell"})
        cancel = self.dir / "cancel"
        script = ip.render_root_script(p, str(cancel))
        f = self.dir / "s.sh"
        f.write_text(script)
        self.assertEqual(subprocess.run(["bash", "-n", str(f)]).returncode, 0)
        for s in p.privileged:
            self.assertIn(f"step {shlex.quote(s.id)} ", script)
        cancel.touch()                      # canceled before start -> all skip
        out = subprocess.run(["bash", str(f)], capture_output=True, text=True).stdout
        marks = [ip.parse_mark(l) for l in out.splitlines() if ip.parse_mark(l)]
        self.assertEqual([m[1] for m in marks], ["skip"] * len(p.privileged))

    def test_root_script_runs_steps_and_keeps_going(self):
        p = ip.Plan([ip.Step("a", "A", ["false"], privileged=True),
                     ip.Step("b", "B", ["printf", "no newline"], privileged=True)], {}, [], [], [])
        f = self.dir / "s.sh"
        f.write_text(ip.render_root_script(p))
        out = subprocess.run(["bash", str(f)], capture_output=True, text=True).stdout
        marks = [ip.parse_mark(l) for l in out.splitlines() if ip.parse_mark(l)]
        self.assertEqual(marks, [("a", "start"), ("a", "fail"), ("b", "start"), ("b", "ok")])
        self.assertIn("no newline", out)

    def test_parse_mark(self):
        self.assertEqual(ip.parse_mark("::shellhub-step copr:a/b fail 3"), ("copr:a/b", "fail"))
        self.assertEqual(ip.split_mark("100%::shellhub-step dnf ok"), ("100%", ("dnf", "ok")))
        self.assertIsNone(ip.parse_mark("::shellhub-step"))
        self.assertIsNone(ip.parse_mark("hello"))


# ------------------------------------------------------------ record

class RecordTest(Base):
    def test_merge_only_counts_new_packages(self):
        p = self.plan(["caelestia", "midnight"], have={"quickshell"}, qs_from_repo=QS_ID)
        done = {s.id for s in p.steps} - {"stage:midnight"}
        before = {"quickshell", "fish", "bash"}
        after = {"fish", "bash", "cava", "quickshell-git", "libcava", "sndio", "caelestia-shell"}
        rec = ip.merge_record({"packages": ["old"]}, p, before=before, after=after, done=done, when="t")
        self.assertEqual(rec["packages"], ["caelestia-shell", "cava", "libcava", "old"])
        self.assertEqual(rec["dependencies"], ["sndio"])
        self.assertEqual(rec["swaps"], [{"from": "quickshell", "to": "quickshell-git", "from_repo": QS_ID}])
        self.assertNotIn("quickshell-git", rec["packages"])         # swapped, not added
        self.assertEqual(rec["coprs"], p.coprs)
        self.assertEqual(rec["profiles"], ["caelestia"])
        self.assertEqual(rec["flatpaks"], ["org.example.App"])
        # a profile that was in the store before the install is not the installer's
        p2 = self.plan(["caelestia", "midnight"], have={"quickshell"}, have_profiles={"caelestia"})
        self.assertEqual(ip.merge_record({}, p2, before, after, {s.id for s in p2.steps})["profiles"], ["midnight"])
        self.assertTrue(rec["history"][-1]["swapped"])
        json.dumps(rec)
        # second run: nothing new, nothing lost
        rec2 = ip.merge_record(rec, p, before=after, after=after, done=done, when="t2")
        for k in ("packages", "dependencies", "coprs", "swaps", "profiles"):
            self.assertEqual(rec2[k], rec[k], k)

    def test_failed_steps_not_recorded(self):
        p = self.plan(["caelestia"], have={"quickshell"})
        rec = ip.merge_record({}, p, before={"quickshell"}, after={"quickshell"}, done=set())
        self.assertEqual((rec["packages"], rec["coprs"], rec["swaps"], rec["flatpaks"]), ([], [], [], []))

    def test_missing_after(self):
        p = self.plan(["caelestia"], have={"quickshell"})
        miss = ip.missing_after(p, after=set(p.packages) - {"fish"})
        self.assertEqual(miss, ["fish", "quickshell-git"])


# ------------------------------------------------------------ uninstall

class UninstallTest(Base):
    def setUp(self):
        super().setUp()
        self.store = self.dir / "profiles"
        for n in ("a", "b", "c", ".b.new"):
            (self.store / n).mkdir(parents=True)
        self.work = self.dir / "work"
        self.work.mkdir()

    def test_store_listing_only_recorded_and_protects_active(self):
        got = ip.store_profiles(self.store, active="b", only={"a", "b"}, busy=set())
        self.assertEqual([(i, ok) for i, ok, _ in got], [("a", True), ("b", False)])
        got = ip.store_profiles(self.store, active="b", only={"a", "c"}, busy={"c"})
        self.assertEqual([(i, ok) for i, ok, _ in got], [("a", True), ("c", False)])

    def test_plan_refuses_unsafe(self):
        for bad in ("../base", ".b.new", "b", "a/../..", "c"):
            with self.assertRaises(ValueError):
                ip.uninstall_plan([bad], [], [], [], store=self.store, active="b", busy={"c"})
        with self.assertRaises(ValueError):           # packages without a protected list
            ip.uninstall_plan([], ["pk"], [], [], store=self.store)

    def test_packages_keep_list_and_protection(self):
        installed = {"pk", "dep", "mine", "hyprland", "quickshell-git", "later"}
        p = ip.uninstall_plan(["a"], ["pk", "hyprland", "gone"], ["x/y"], ["org.example.F"], store=self.store,
                              installed=installed, ours={"pk", "dep", "hyprland", "gone"},
                              keep=POLICY.keep, workdir=self.work)
        self.assertEqual(p.packages, ["pk"])                # keep-list and not-installed dropped
        self.assertEqual(p.kept, ["hyprland"])
        rm = self.step(p, "dnf-remove")
        pf = self.work / "protected-packages.conf"
        self.assertEqual(rm.argv[:5], ["bash", "-c", ip.PROTECTED_RM_SH, "shellhub-remove", str(pf)])
        self.assertEqual(rm.argv[5:], ["dnf", f"--setopt=protected_packages={ip.DNF_PROTECTED_DEFAULT},glob:{pf}",
                                       "remove", "-y", "pk"])
        # the wrapper refuses without the list, runs the command with it
        r = subprocess.run(["bash", "-c", ip.PROTECTED_RM_SH, "x", str(pf), "echo", "ran"], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        pf.write_text(p.files["protected-packages.conf"])
        r = subprocess.run(["bash", "-c", ip.PROTECTED_RM_SH, "x", str(pf), "echo", "ran"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout), (0, "ran\n"))
        prot = set(p.files["protected-packages.conf"].split())
        # everything you have that the installer did not add, and the keep-list
        self.assertEqual(prot, {"mine", "later", "quickshell-git", "hyprland"})
        self.assertEqual([s.privileged for s in p.steps], [False, False, True, True])
        self.assertEqual(p.steps[0].argv, ["rm", "-rf", "--", str(self.store / "a")])

    def test_order_and_swap_back(self):
        sw = [{"from": "quickshell", "to": "quickshell-git", "from_repo": QS_ID}]
        p = ip.uninstall_plan([], ["pk"], ["errornointernet/quickshell"], [], swaps=sw, store=self.store,
                              installed={"pk", "quickshell-git"}, ours={"pk"}, keep=POLICY.keep,
                              copr_enabled={"errornointernet/quickshell"}, workdir=self.work)
        self.assertEqual([s.id for s in p.steps],
                         ["dnf-remove", "swap-back:quickshell-git", "copr-remove:errornointernet/quickshell"])
        self.assertEqual(self.step(p, "swap-back:quickshell-git").argv,
                         ["dnf", "swap", "-y", f"--from-repo={QS_ID}", "quickshell-git", "quickshell"])
        p = ip.uninstall_plan([], [], [], [], swaps=sw, store=self.store)      # repo gone: let dnf pick
        self.assertEqual(p.steps[0].argv, ["dnf", "swap", "-y", "quickshell-git", "quickshell"])

    def test_forget(self):
        old = {"packages": ["a", "b"], "coprs": ["x/y"], "flatpaks": ["f"], "profiles": ["p", "q"],
               "swaps": [{"from": "quickshell", "to": "quickshell-git"}], "dependencies": ["d"]}
        plan = ip.Plan([], {}, ["p"], ["a"], ["x/y"])
        rec = ip.forget(old, plan, done={"remove:p", "dnf-remove", "swap-back:quickshell-git"})
        self.assertEqual(rec["packages"], ["b"])
        self.assertEqual(rec["profiles"], ["q"])
        self.assertEqual(rec["coprs"], ["x/y"])      # its step did not succeed
        self.assertEqual(rec["swaps"], [])
        self.assertEqual(rec["flatpaks"], ["f"])


# ------------------------------------------------------------ runner

class RunnerTest(Base):
    def test_dry_run_runs_nothing(self):
        from shellhub.gui import runner
        p = self.plan(["caelestia", "midnight", "caelestia-hud"], have={"quickshell"})
        p.steps.insert(0, ip.Step("boom", "Boom", ["touch", str(self.dir / "MUST-NOT-EXIST")]))
        p.steps.insert(len(p.steps) - 1, ip.Step("boom2", "Boom", ["touch", str(self.dir / "NOR-THIS")],
                                                 privileged=True))
        events = []
        r = runner.Runner(p, events.append, dry_run=True, script=self.dir / "s.sh", dry_delay=0,
                          installed=lambda: self.fail("dry run looked at rpm"))
        r._run()
        self.assertFalse((self.dir / "MUST-NOT-EXIST").exists())
        self.assertFalse((self.dir / "NOR-THIS").exists())
        done = events[-1][1]
        self.assertEqual(done["failed"], [])
        self.assertEqual([s.id for s in done["skipped"]], ["local:weird"])
        log = "".join(e[1] for e in events if e[0] == "log")
        self.assertIn("pkexec /usr/bin/bash", log)      # never a `bash` found in the user's PATH
        self.assertIn("[dry-run]", log)

    def test_real_run_with_stub_root(self):
        """Non-dry run: user steps and the root script (run with plain bash
        instead of pkexec, only harmless commands)."""
        from shellhub.gui import runner
        out = self.dir / "out"
        p = ip.Plan([ip.Step("u1", "U1", ["true"]),
                     ip.Step("r1", "R1", ["bash", "-c", f"echo r1 >> {out}"], privileged=True),
                     ip.Step("r2", "R2", ["false"], privileged=True),
                     ip.Step("u2", "U2", ["sh", "-c", "exit 3"]),
                     ip.Step("r3", "R3", ["bash", "-c", f"echo r3 >> {out}"], privileged=True),  # not contiguous
                     ip.Step("u3", "U3", None)], {}, [], ["want", "have"], [])
        p.steps.insert(2, ip.Step("dnf", "install", ["dnf", "install", "-y", "x"], privileged=True, kind="dnf"))
        p.steps[2].argv = ["true", "install"]          # stand-in for dnf; kind/argv[1] mark it as the install
        script, cancel = runner.write_root_script(p, self.dir)
        events, recorded = [], []
        r = runner.Runner(p, events.append, dry_run=False, script=script, cancel_file=cancel,
                          record=lambda *a: recorded.append(a), installed=lambda: {"have"})
        r.root_cmd = ["bash"]
        r._run()
        self.assertEqual(out.read_text().split(), ["r1", "r3"])      # each root step ran once
        done = events[-1][1]
        self.assertEqual(sorted(s.id for s in done["ok"]), ["dnf", "r1", "r3", "u1"])
        self.assertEqual(sorted(s.id for s in done["failed"]), ["r2", "u2"])   # visible, not "done"
        self.assertEqual([s.id for s in done["skipped"]], ["u3"])
        self.assertEqual(done["missing"], ["want"])
        self.assertEqual(recorded[0][0], {"dnf", "r1", "r3", "u1"})

    def test_root_refused(self):
        from shellhub.gui import runner
        p = ip.Plan([ip.Step("r1", "R1", ["true"], privileged=True)], {}, [], [], [])
        script, cancel = runner.write_root_script(p, self.dir)
        events = []
        r = runner.Runner(p, events.append, dry_run=False, script=script, installed=set)
        r.root_cmd = ["sh", "-c", "exit 126"]
        r._run()
        self.assertEqual([s.id for s in events[-1][1]["failed"]], ["r1"])
        self.assertIn("refused", "".join(e[1] for e in events if e[0] == "log"))

    def test_uninstall_run_reports_no_missing(self):
        from shellhub.gui import runner
        work = self.dir / "w"
        work.mkdir()
        p = ip.uninstall_plan([], ["pk"], [], [], swaps=[{"from": "quickshell", "to": "quickshell-git"}],
                              installed={"pk"}, ours={"pk"}, workdir=work)
        for s in p.steps:                   # harmless stand-ins, same ids
            s.argv = ["true"]
        script, _ = runner.write_root_script(p, work)
        events = []
        r = runner.Runner(p, events.append, dry_run=False, script=script, installed=set)
        r.root_cmd = ["bash"]
        r._run()
        done = events[-1][1]
        self.assertEqual(done["missing"], [])
        self.assertEqual(len(done["ok"]), 2)
        self.assertTrue((work / "protected-packages.conf").is_file())

    def test_plan_files_written_next_to_script(self):
        from shellhub.gui import runner
        p = ip.Plan([ip.Step("r", "R", ["true"], privileged=True)], {}, [], [], [], files={"x.conf": "a\n"})
        script, _ = runner.write_root_script(p, self.dir)
        self.assertEqual((self.dir / "x.conf").read_text(), "a\n")
        self.assertEqual(stat.S_IMODE(script.stat().st_mode), 0o600)


# ------------------------------------------------------------ hardening (review 2026-12-07)

class HardeningTest(Base):
    def test_bad_names_never_reach_a_root_command(self):
        """A recipe "package" that is an option, a URL or a path is refused."""
        r = recipe.Recipe("evil", {"id": "evil", "group": "shell", "deps": {
            "dnf": ["--setopt=gpgcheck=0", "https://x.example/y.rpm", "/tmp/z.rpm", "ok-pkg", "gtk+", "libstdc++"],
            "copr": [{"repo": "celestelove/caelestia", "packages": ["--nogpgcheck"]}],
            "flatpak": ["--system", "org.example.Good"]}}, self.dir / "evil.toml")
        p = ip.build_plan([r], [], policy=POLICY, home=self.home, cache=self.dir / "c", project=self.dir / "p")
        self.assertEqual(p.packages, ["gtk+", "libstdc++", "ok-pkg"])
        for bad in ("--setopt=gpgcheck=0", "https://x.example/y.rpm", "/tmp/z.rpm", "--nogpgcheck", "--system"):
            self.assertIn("refused", p.left_out[bad])
            self.assertFalse(any(bad in (s.argv or []) for s in p.steps), bad)
        self.assertEqual(p.flatpaks, ["org.example.Good"])
        # a malformed policy COPR is never enabled
        pol = ip.Policy(coprs={"evil/x;rm -rf /": ["ok-pkg"], "a/b": ["--x"]})
        p = ip.build_plan([r], [], policy=pol, home=self.home, cache=self.dir / "c", project=self.dir / "p")
        self.assertEqual(p.coprs, [])
        self.assertLessEqual({"evil/x;rm -rf /", "a/b"}, {repo for repo, _ in p.ignored_coprs})

    def test_new_copr_never_takes_over_installed_packages(self):
        """includepkgs of a COPR shell-hub enables leave out patterns that
        match what you already have (e.g. Hyprland from another COPR)."""
        pol = ip.Policy(coprs={"sdegler/hyprland": ["hypr*", "aquamarine*", "uwsm"]})
        hypr = {"id": "h", "copr": [{"repo": "sdegler/hyprland", "packages": ["hyprland", "hyprpolkitagent", "uwsm"]}]}
        p = self.plan([], [hypr], policy=pol, have={"hyprland", "hyprutils", "aquamarine"})
        step = self.step(p, "copr:sdegler/hyprland")
        self.assertEqual(step.argv[7], "uwsm,hyprpolkitagent")       # not hypr* / aquamarine*
        self.assertIn("sdegler/hyprland=uwsm", step.argv[8:])         # its coprdep limit too
        self.assertIn("not the packages you already have", step.detail)
        p = self.plan([], [hypr], policy=pol)                          # fresh system: the whole list
        self.assertEqual(self.step(p, "copr:sdegler/hyprland").argv[7], "hypr*,aquamarine*,uwsm")
        self.assertEqual(ip.limit_for(["a*", "b"], {"a1"}, ["a2"]), ["b", "a2"])

    def test_root_script_comments_stay_comments(self):
        p = ip.Plan([ip.Step("s", "Swap x\ntouch /tmp/PWNED-shellhub #", ["true"], privileged=True)],
                    {}, [], [], [])
        script = ip.render_root_script(p)
        self.assertNotIn("\ntouch /tmp/PWNED-shellhub", script)
        self.assertIn("umask 022", script)
        self.assertIn("PATH=/usr/sbin:/usr/bin", script)
        manual = ip.Plan([ip.Step("m", "M", None, detail="see notes\nrm -rf ~")], {}, [], [], [])
        self.assertNotIn("\nrm -rf", ip.commands_text(manual))

    def test_record_without_a_before_list_adds_no_packages(self):
        """rpm could not be read before the install: nothing the plan asked
        for may be recorded as the installer's (uninstall would remove it)."""
        p = self.plan(["caelestia"], have=set())
        rec = ip.merge_record({}, p, before=set(), after=set(p.packages) | {"bash"},
                              done={s.id for s in p.steps}, when="t")
        self.assertEqual((rec["packages"], rec["dependencies"]), ([], []))
        self.assertEqual(rec["coprs"], p.coprs)                     # steps that ran are still recorded

    def test_uninstall_refuses_a_tampered_record(self):
        store = self.dir / "profiles"
        store.mkdir()
        for kw in ({"coprs": ["x/y;reboot"]}, {"flatpaks": ["--system"]},
                   {"swaps": [{"from": "quickshell", "to": "--setopt=x=1"}]},
                   {"packages": ["--setopt=protected_packages="]}):
            args = {"packages": [], "coprs": [], "flatpaks": [], **kw}
            with self.assertRaises(ValueError, msg=kw):
                ip.uninstall_plan([], args["packages"], args["coprs"], args["flatpaks"],
                                  swaps=kw.get("swaps", ()), store=store, installed=set(), workdir=self.dir)
        # an odd from_repo is only dropped (dnf picks the repo), never passed on
        p = ip.uninstall_plan([], [], [], [], swaps=[{"from": "a", "to": "b", "from_repo": "x --nogpgcheck"}],
                              store=store)
        self.assertEqual(p.steps[0].argv, ["dnf", "swap", "-y", "b", "a"])

    def test_runner_always_reports_done(self):
        from shellhub.gui import runner
        p = ip.Plan([ip.Step("u", "U", ["true"])], {}, [], [], [])
        events = []
        r = runner.Runner(p, events.append, dry_run=False, installed=set)
        r._run_user = lambda s: (_ for _ in ()).throw(RuntimeError("boom"))
        r._run_safe()
        self.assertEqual(events[-1][0], "done")
        self.assertEqual([s.id for s in events[-1][1]["skipped"]], ["u"])
        self.assertEqual(runner.Runner(p, events.append, dry_run=True).root_cmd, ["pkexec", "/usr/bin/bash"])

    def test_remove_workdir_only_removes_its_own(self):
        from shellhub.gui import runner
        d = runner.make_workdir()
        runner.remove_workdir(d)
        self.assertFalse(d.exists())
        other = self.dir / (runner.WORKDIR_PREFIX + "x")         # not in the temp dir itself
        other.mkdir()
        runner.remove_workdir(other)
        self.assertTrue(other.exists())


# ------------------------------------------------------------ the real recipes

class AllShellsTest(unittest.TestCase):
    """Every real recipe + default extras, as on this machine (stable
    quickshell, the user's own COPRs, sdegler's Hyprland)."""
    def test_all_shells(self):
        recs = recipe.all_recipes()
        extras = [e for e in ip.load_extras() if e.get("default")]
        user_coprs = {"sdegler/hyprland", "errornointernet/quickshell", "erikreider/SwayNotificationCenter",
                      "scottames/awww", "alternateved/eza", "avengemedia/dms"}
        have = {"quickshell", "hyprland", "noctalia", "tuned-ppd"}
        pol = ip.load_policy()
        p = ip.build_plan(recs, extras, have=have, copr_enabled=user_coprs, policy=pol,
                          qs_from_repo=QS_ID, home=Path("/h"), cache=Path("/c"), project=Path("/p"))
        self.assertTrue(set(p.coprs) <= set(pol.coprs))
        self.assertFalse(set(p.coprs) & user_coprs)
        for s in p.steps:
            if s.kind == "copr":
                self.assertIn(s.id.split(":", 1)[1], pol.coprs)
        self.assertEqual(self.step(p, "quickshell-git").argv[:4], ["dnf", "swap", "-y", f"--from-repo={QS_ID}"])
        self.assertFalse({"quickshell", "quickshell-git"} & set(p.packages))
        self.assertFalse(set(pol.skip) & set(p.packages))
        self.assertFalse(set(pol.rename) & set(p.packages))
        kinds = [s.kind for s in p.steps]
        self.assertLess(max(i for i, k in enumerate(kinds) if k == "copr"), kinds.index("quickshell"))
        # after the main install: quickshell-git builds against those packages,
        # and its install has to be in place before the AUR step
        self.assertLess(kinds.index("dnf"), kinds.index("quickshell"))
        self.assertEqual(kinds[-1], "setup")
        self.assertTrue(all(s.argv is None for s in p.steps if s.kind == "local"))   # notes only today
        for s in p.steps:                       # nothing in the user's home runs as root
            if s.privileged:
                self.assertFalse(any(a.startswith(("/h", "~")) for a in s.argv), s.id)

    step = staticmethod(Base.step)


class DepsRenderTest(Base):
    def test_render_json(self):
        out = json.loads(deps.render(["caelestia"], "json"))
        self.assertIn("named", out)
        self.assertIn("quickshell-git", out["named"])


class FedoraTest(unittest.TestCase):
    def test_is_fedora(self):
        self.assertTrue(ip.is_fedora('NAME="Fedora Linux"\nID=fedora\nVERSION_ID=45\n'))
        self.assertFalse(ip.is_fedora("ID=arch\n"))

    def test_copr_states(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "_copr:copr.fedorainfracloud.org:a:b.repo").write_text("[copr:copr.fedorainfracloud.org:a:b]\nenabled=1\n")
            (d / "_copr:copr.fedorainfracloud.org:group_g:p.repo").write_text(
                "[copr:copr.fedorainfracloud.org:group_g:p]\nenabled=0\n[coprdep:x]\nenabled=1\n")
            ov = d / "override.d"
            ov.mkdir()
            self.assertEqual(ip.copr_states(d, ov), {"a/b": True, "@g/p": False})
            self.assertEqual(ip.enabled_coprs(d, ov), {"a/b"})
            # `dnf config-manager setopt <id>.enabled=0` writes an override, not the repo file
            (ov / "99-config_manager.repo").write_text(
                "[copr:copr.fedorainfracloud.org:a:b]\nenabled = 0\nincludepkgs = x\n")
            self.assertEqual(ip.enabled_coprs(d, ov), set())
            self.assertEqual(ip.copr_states(d, ov), {"a/b": False, "@g/p": False})


if __name__ == "__main__":
    unittest.main()
