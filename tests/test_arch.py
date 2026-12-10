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
        self.assertEqual(au.argv[:4], ["yay", "-S", "--needed", "--noconfirm"])
        self.assertIn("libcava", au.argv)
        self.assertIn("libastal-4-git", au.argv)

        qs = self.step(p, "quickshell-git")
        self.assertIsNotNone(qs)
        self.assertEqual(qs.argv[:4], ["pacman", "-S", "--needed", "--noconfirm"])

    def test_quickshell_swap_removes_the_old_package_first(self):
        p = self.plan(have={"quickshell"}, aur_helper="yay")
        qs = self.step(p, "quickshell-git")
        self.assertIsNotNone(qs)
        self.assertTrue(qs.privileged)
        self.assertEqual(qs.argv[:5], ["bash", "-c", ip.PACMAN_SWAP_SH, "shellhub-swap", "quickshell"])
        self.assertEqual(qs.argv[5:8], ["pacman", "-S", "--needed"])
        self.assertEqual(qs.argv[-1], "quickshell-git")
        self.assertEqual(p.quickshell["action"], "swap")
        self.assertNotIn("quickshell", p.packages)
        self.assertNotIn("quickshell-git", p.packages)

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
