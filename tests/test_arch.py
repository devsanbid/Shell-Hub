"""Arch Linux support: distro detection, the package-name table, and the
Arch plan (pacman repo packages, AUR through yay/paru, no COPRs, pacman -R).

Run from the checkout: PYTHONPATH=$PWD python3 tests/test_arch.py
"""
import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shellhub import arch, deps, distro, installer_plan as ip, paths, recipe  # noqa: E402

OS_RELEASES = {
    "fedora": """
        NAME="Fedora Linux"
        ID=fedora
        ID_LIKE=""
    """,
    "omarchy": """
        NAME="Omarchy"
        ID=omarchy
        ID_LIKE=arch
    """,
    "arch": """
        NAME="Arch Linux"
        ID=arch
        ID_LIKE=arch
        """,
    "cachyos": """
        NAME="CachyOS Linux"
        ID=cachyos
        ID_LIKE=arch
    """,
    "nobara": """
        NAME="Nobara Linux"
        ID=nobara
        ID_LIKE="fedora"
    """,
    "debian": """
        NAME="Debian"
        ID=debian
        ID_LIKE=""
    """,
}

RECIPES = {
    "archshell": """
        name = "Arch shell"
        group = "shell"
        upstream = "x/archshell"
        status = "staged"
        [[files]]
        from = "x"
        to = "quickshell/archshell"
        [deps]
        dnf = ["fish", "sddm", "astal-gtk4", "libcava", "python3-gobject", "quickshell-git",
               "already-here", "not-a-real-package"]
        copr = [{ repo = "errornointernet/quickshell", packages = ["quickshell-git"] },
                { repo = "celestelove/caelestia", packages = ["caelestia-shell"] }]
        flatpak = ["org.example.App"]
    """,
    "conflicting": """
        name = "Conflicting deps"
        group = "shell"
        upstream = "x/conflicting"
        [deps]
        dnf = ["fish", "swaylock", "swaylock-effects", "qt6ct", "qt6ct-kde"]
    """,
}

POLICY = ip.Policy(
    coprs={"errornointernet/quickshell": ["quickshell", "quickshell-git"]},
    quickshell_repo="errornointernet/quickshell",
    rename={}, skip={},
    keep=["hyprland*", "quickshell*", "noctalia", "python3-gobject"],
)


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
        self.rec = recipe.load("archshell")
        self.home = self.dir / "home"

    def tearDown(self):
        paths.RECIPES = self._old
        self.tmp.cleanup()

    def plan(self, **kw):
        kw.setdefault("home", self.home)
        kw.setdefault("cache", self.dir / "cache")
        kw.setdefault("project", self.dir / "proj")
        kw.setdefault("policy", POLICY)
        kw.setdefault("distro_name", distro.ARCH)
        return ip.build_plan([self.rec], [], **kw)

    @staticmethod
    def step(p, sid):
        return next((s for s in p.steps if s.id == sid), None)


class DetectTest(unittest.TestCase):
    def test_identify(self):
        expect = {"fedora": distro.FEDORA, "nobara": distro.FEDORA,
                  "omarchy": distro.ARCH, "arch": distro.ARCH, "cachyos": distro.ARCH,
                  "debian": distro.UNKNOWN}
        for name, text in OS_RELEASES.items():
            self.assertEqual(distro.identify(textwrap.dedent(text)), expect[name], name)

    def test_env_override_wins(self):
        old = os.environ.get("SHELLHUB_DISTRO")
        os.environ["SHELLHUB_DISTRO"] = "arch"
        try:
            self.assertEqual(distro.current(), distro.ARCH)
        finally:
            if old is None:
                os.environ.pop("SHELLHUB_DISTRO", None)
            else:
                os.environ["SHELLHUB_DISTRO"] = old
        self.assertEqual(distro.label(distro.ARCH), "Arch")


class PackageMapTest(unittest.TestCase):
    def test_translate_rename_skip_and_aur(self):
        m = arch.load()
        out, skipped, renamed = m.translate(
            ["fish", "astal-gtk4", "sddm", "python3-gobject", "libcava", "nope"])
        self.assertEqual(out, ["fish", "libastal-4-git", "python-gobject", "libcava", "nope"])
        self.assertEqual(skipped, {"sddm": m.skip["sddm"]})
        self.assertEqual(renamed, {"astal-gtk4": ["libastal-4-git"],
                                   "python3-gobject": ["python-gobject"]})
        self.assertTrue(m.is_aur("libcava"))
        self.assertFalse(m.is_aur("fish"))

    def test_keep_list_is_translated(self):
        m = arch.load()
        keep = m.keep_for_uninstall(["python3-gobject", "hyprland*", "quickshell"])
        self.assertIn("python-gobject", keep)
        self.assertIn("hyprland*", keep)
        self.assertIn("quickshell", keep)
        self.assertIn("pacman", keep)
        self.assertTrue(m.match_keep("hyprland", keep))


class DepsTest(Base):
    def test_collect_translates_and_drops_coprs(self):
        d = deps.collect_from([self.rec], have={"already-here"}, distro_name=distro.ARCH)
        self.assertEqual(d["distro"], distro.ARCH)
        self.assertEqual(d["copr"], {})
        self.assertNotIn("sddm", d["named"])             # skipped
        self.assertIn("libastal-4-git", d["named"])      # renamed
        self.assertIn("caelestia-shell", d["named"])     # came from a COPR
        self.assertNotIn("already-here", d["dnf"])       # already installed
        self.assertIn("libcava", d["aur"])
        self.assertEqual(d["copr_all"]["errornointernet/quickshell"], ["quickshell-git"])


class PlanTest(Base):
    def test_arch_plan_uses_pacman_and_aur_no_copr(self):
        p = self.plan(have={"already-here"}, aur_helper="yay")
        self.assertEqual(p.distro, distro.ARCH)
        self.assertEqual(p.coprs, [])
        self.assertEqual([s for s in p.steps if s.kind == "copr"], [])
        self.assertIn("sddm", p.left_out)
        self.assertIn("not-a-real-package", p.packages)    # passed to the script, which skips unknown names
        self.assertIn("fish", p.packages)
        self.assertIn("libastal-4-git", p.packages)
        self.assertIn("libcava", p.packages)                 # AUR, still a package
        self.assertIn("libcava", p.aur)

        repo = self.step(p, "dnf")
        self.assertIsNotNone(repo)
        self.assertTrue(repo.privileged)
        self.assertEqual(repo.argv[:3], ["bash", "-c", ip.PACMAN_INSTALL_SH])
        self.assertIn("fish", repo.argv)
        self.assertNotIn("libcava", repo.argv)               # AUR, not pacman
        self.assertNotIn("libastal-4-git", repo.argv)        # AUR, not pacman

        au = self.step(p, "aur")
        self.assertIsNotNone(au)
        self.assertFalse(au.privileged)
        self.assertEqual(au.argv[:4], ["bash", "-c", ip.AUR_INSTALL_SH, "shellhub-aur"])
        self.assertIn("yay", au.argv)
        self.assertIn("libcava", au.argv)
        self.assertIn("libastal-4-git", au.argv)

        qs = self.step(p, "quickshell-git")
        self.assertIsNotNone(qs)
        self.assertFalse(qs.privileged)
        self.assertEqual(qs.argv[:5], ["yay", "-S", "--needed", "--noconfirm", "--sudoloop"])
        self.assertEqual(qs.argv[-1], "quickshell-git")

    def test_quickshell_swap_removes_the_old_package_first(self):
        p = self.plan(have={"quickshell"}, aur_helper="yay")
        qs = self.step(p, "quickshell-git")
        self.assertIsNotNone(qs)
        self.assertFalse(qs.privileged)
        self.assertEqual(qs.argv[:5], ["bash", "-c", ip.PACMAN_SWAP_SH, "shellhub-swap", "quickshell"])
        self.assertEqual(qs.argv[5:9], ["yay", "-S", "--needed", "--noconfirm"])
        self.assertEqual(qs.argv[-1], "quickshell-git")
        self.assertEqual(p.quickshell["action"], "swap")
        self.assertNotIn("quickshell", p.packages)
        self.assertNotIn("quickshell-git", p.packages)
        self.assertIn("-Rdd", ip.PACMAN_SWAP_SH)       # omarchy depends on quickshell
        self.assertIn("sudo", ip.PACMAN_SWAP_SH)       # this step runs as the user

    def test_aur_package_replaces_the_repo_package_it_provides(self):
        r = recipe.load("conflicting")
        p = ip.build_plan([r], [], home=self.home, cache=self.dir / "cache",
                          project=self.dir / "proj", policy=POLICY,
                          distro_name=distro.ARCH, aur_helper="yay")
        self.assertNotIn("swaylock", p.packages)
        self.assertNotIn("qt6ct", p.packages)
        self.assertIn("swaylock-effects", p.aur)
        self.assertIn("qt6ct-kde", p.aur)
        self.assertIn("swaylock", p.left_out)
        self.assertIn("swaylock-effects", p.left_out["swaylock"])
        repo = self.step(p, "dnf").argv
        self.assertNotIn("swaylock", repo)
        self.assertNotIn("qt6ct", repo)

    def test_aur_left_out_without_a_helper(self):
        p = self.plan(aur_helper="")
        self.assertIsNone(self.step(p, "aur"))
        self.assertIn("libcava", p.left_out)
        self.assertIn("yay or paru", p.left_out["libcava"])

    def test_fedora_plan_is_unchanged(self):
        p = self.plan(distro_name=distro.FEDORA)
        self.assertEqual(p.distro, distro.FEDORA)
        dnf = self.step(p, "dnf")
        self.assertEqual(dnf.argv[:5], ["dnf", "install", "-y", "--skip-unavailable", "--skip-broken"])


class SwapScriptTest(unittest.TestCase):
    """PACMAN_SWAP_SH against fake pacman/sudo: the removal must skip the
    dependency check (-Rdd) and the old package must come back if the install
    fails."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.log = self.dir / "log"
        self.log.write_text("")
        (self.bin / "sudo").write_text('#!/usr/bin/env bash\n[ "${1:-}" = "--" ] && shift\nexec "$@"\n')
        (self.bin / "pacman").write_text(
            '#!/usr/bin/env bash\necho "pacman $*" >> "$LOG"\ncase "${1:-}" in\n'
            '  -Q|-Rdd|-S) exit 0 ;;\nesac\nexit 0\n')
        for f in self.bin.iterdir():
            f.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def run_swap(self, install):
        import subprocess
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", LOG=str(self.log))
        r = subprocess.run(["bash", "-c", ip.PACMAN_SWAP_SH, "shellhub-swap", "quickshell", *install],
                           env=env, capture_output=True, text=True)
        return r, self.log.read_text()

    def test_removes_with_rdd_and_installs(self):
        r, log = self.run_swap(["true"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pacman -Rdd --noconfirm -- quickshell", log)
        self.assertNotIn("-R --", log)
        self.assertNotIn("pacman -S ", log)

    def test_puts_the_old_package_back_when_the_install_fails(self):
        r, log = self.run_swap(["false"])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pacman -Rdd --noconfirm -- quickshell", log)
        self.assertIn("pacman -S --needed --noconfirm -- quickshell", log)


class AurInstallScriptTest(unittest.TestCase):
    """AUR_INSTALL_SH: one failing package must not stop the others."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.helper = self.dir / "yay"
        self.log = self.dir / "log"
        self.log.write_text("")
        self.helper.write_text(textwrap.dedent("""\
            #!/usr/bin/env bash
            echo "yay $*" >> "$LOG"
            pkgs=(); seen=0
            for a in "$@"; do
              [ "$a" = "--" ] && { seen=1; continue; }
              [ "$seen" -eq 1 ] && pkgs+=("$a")
            done
            [ ${#pkgs[@]} -gt 1 ] && exit 1
            [ "${pkgs[0]:-}" = "bad" ] && exit 1
            exit 0
        """))
        self.helper.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def test_falls_back_to_one_package_at_a_time(self):
        import subprocess
        env = dict(os.environ, LOG=str(self.log))
        r = subprocess.run(["bash", "-c", ip.AUR_INSTALL_SH, "shellhub-aur",
                            str(self.helper), "good", "bad"], env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("good bad", self.log.read_text())     # the combined try
        self.assertIn("yay -S --needed --noconfirm --sudoloop -- good", self.log.read_text())
        self.assertIn("yay -S --needed --noconfirm --sudoloop -- bad", self.log.read_text())
        self.assertIn("bad", r.stderr)


class UninstallTest(Base):
    def test_pacman_remove_translates_keep(self):
        p = ip.uninstall_plan([], ["fish", "hyprland", "python-gobject", "libcava"],
                              ["errornointernet/quickshell"], ["org.example.App"],
                              store=self.dir / "profiles", installed={"fish", "hyprland",
                              "python-gobject", "libcava"}, keep=POLICY.keep,
                              workdir=self.dir, distro_name=distro.ARCH)
        self.assertIn("hyprland", p.kept)
        self.assertIn("python-gobject", p.kept)
        self.assertEqual(p.packages, ["fish", "libcava"])
        self.assertEqual(p.coprs, [])
        rm = self.step(p, "dnf-remove")
        self.assertTrue(rm.privileged)
        self.assertEqual(rm.argv[:5], ["pacman", "-R", "--noconfirm", "--", "fish"])
        self.assertNotIn("hyprland", rm.argv)
        self.assertIsNone(self.step(p, "copr-remove:errornointernet/quickshell"))


if __name__ == "__main__":
    unittest.main()
