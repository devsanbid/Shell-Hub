"""Staging: anime patches must apply, the store swap never leaves the
profile's directory missing, runtime files survive a re-stage."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shellhub import paths, stage
from shellhub.recipe import load


class StageTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        home = Path(self.td.name)
        self.home = home
        self.p = mock.patch.multiple(
            paths, HOME=home, CONFIG=home / ".config", ROOT=home / ".config/shell-hub",
            STORE=home / ".config/shell-hub/profiles", RECIPES=home / "recipes",
            UPSTREAM=home / "upstream")
        self.p.start()
        repo = home / "upstream" / "me__shell"
        (repo / "qml").mkdir(parents=True)
        (repo / "qml" / "shell.qml").write_text("Bar {}\nWaifu {}\n")
        (repo / "qml" / "waifu").mkdir()
        (repo / "qml" / "waifu" / "w.qml").write_text("x")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (home / "recipes" / "patches" / "s").mkdir(parents=True)
        (home / "recipes" / "patches" / "s" / "ok.patch").write_text(
            "--- a/qml/shell.qml\n+++ b/qml/shell.qml\n@@ -1,2 +1 @@\n Bar {}\n-Waifu {}\n")
        (home / "recipes" / "patches" / "s" / "bad.patch").write_text(
            "--- a/qml/shell.qml\n+++ b/qml/shell.qml\n@@ -1,2 +1 @@\n Bar {}\n-Booru {}\n")

    def tearDown(self):
        mock.patch.stopall()
        self.td.cleanup()

    def recipe(self, patch, delete='"qml/waifu"'):
        (self.home / "recipes" / "s.toml").write_text(
            f'id="s"\nupstream="me/shell"\n[[files]]\nfrom="qml"\nto="quickshell/s"\n'
            f'[anime]\ndelete=[{delete}]\npatches=["s/{patch}"]\n')
        return load("s")

    def test_patch_and_delete(self):
        m = stage.stage(self.recipe("ok.patch"))
        q = paths.STORE / "s" / "config" / "quickshell" / "s"
        self.assertEqual((q / "shell.qml").read_text(), "Bar {}\n")
        self.assertFalse((q / "waifu").exists())
        self.assertIn("anime: patch s/ok.patch: ok", m["log"])

    def test_failed_anime_patch_stops_staging(self):
        with self.assertRaises(stage.AnimePatchError):
            stage.stage(self.recipe("bad.patch"))
        self.assertFalse((paths.STORE / "s").exists())

    def test_delete_matching_nothing_is_reported(self):
        m = stage.stage(self.recipe("ok.patch", delete='"qml/booru"'))
        self.assertTrue(any("matched nothing: qml/booru" in l for l in m["log"]))

    def test_restage_keeps_runtime_files_and_dir_never_missing(self):
        r = self.recipe("ok.patch")
        stage.stage(r)
        q = paths.STORE / "s" / "config" / "quickshell" / "s"
        (q / "state.json").write_text("{}")          # written by the running shell
        real_swap = stage._swap_in

        def watched(new, dest):
            self.assertTrue(dest.is_dir())
            real_swap(new, dest)
            self.assertTrue(dest.is_dir())
        with mock.patch.object(stage, "_swap_in", side_effect=watched):
            stage.stage(r)
        self.assertEqual((q / "state.json").read_text(), "{}")
        self.assertEqual([p.name for p in paths.STORE.iterdir()], ["s"])  # no leftovers

    def test_swap_in_exchanges(self):
        a, b = self.home / "a", self.home / "b"
        a.mkdir(); b.mkdir()
        (a / "new").write_text("1"); (b / "old").write_text("1")
        stage._swap_in(a, b)
        self.assertTrue((b / "new").exists())
        self.assertFalse(a.exists())

    def test_escaping_relative_link_becomes_a_copy(self):
        repo = self.home / "upstream" / "me__shell"
        (repo / "common" / "D").mkdir(parents=True)
        (repo / "common" / "D" / "x.qml").write_text("X {}")
        os.symlink("../common/D", repo / "qml" / "D")         # dux: DCommon
        os.symlink("shell.qml", repo / "qml" / "inside.qml")  # stays a link
        os.symlink("/usr/share/x", repo / "qml" / "abs")      # stays a link
        stage.stage(self.recipe("ok.patch"))
        q = paths.STORE / "s" / "config" / "quickshell" / "s"
        self.assertFalse((q / "D").is_symlink())
        self.assertEqual((q / "D" / "x.qml").read_text(), "X {}")
        self.assertTrue((q / "inside.qml").is_symlink())
        self.assertEqual(os.readlink(q / "abs"), "/usr/share/x")


    # --- regressions ---------------------------------------------------------

    def test_anime_delete_never_reaches_outside_the_copy(self):
        victim = self.home / "victim"
        victim.mkdir()
        (victim / "precious.txt").write_text("keep")
        repo = self.home / "upstream" / "me__shell"
        os.symlink(victim, repo / "qml" / "out")          # a repo link to the user's files
        stage.stage(self.recipe("ok.patch", delete='"qml/out/*", "qml/waifu"'))
        self.assertEqual((victim / "precious.txt").read_text(), "keep")
        for bad in ('"../../victim"', '"qml/../../../victim/*"', f'"{victim}/*"'):
            with self.subTest(delete=bad), self.assertRaises(ValueError):
                stage.stage(self.recipe("ok.patch", delete=bad))
        self.assertEqual((victim / "precious.txt").read_text(), "keep")

    def test_top_level_delete_is_not_logged_as_anime(self):
        repo = self.home / "upstream" / "me__shell"
        (repo / "qml" / "prebuilt-bin").write_text("ELF")
        (self.home / "recipes" / "s.toml").write_text(
            'id="s"\nupstream="me/shell"\ndelete=["qml/prebuilt-bin"]\n'
            '[[files]]\nfrom="qml"\nto="quickshell/s"\n')
        m = stage.stage(load("s"))
        q = paths.STORE / "s" / "config" / "quickshell" / "s"
        self.assertFalse((q / "prebuilt-bin").exists())
        self.assertIn("removed: deleted qml/prebuilt-bin", m["log"])
        self.assertFalse(any(l.startswith("anime:") for l in m["log"]))
        (self.home / "recipes" / "s.toml").write_text(
            'id="s"\nupstream="me/shell"\ndelete=["../../victim"]\n'
            '[[files]]\nfrom="qml"\nto="quickshell/s"\n')
        with self.assertRaises(ValueError):
            stage.stage(load("s"))

    def write(self, body):
        (self.home / "recipes" / "s.toml").write_text(f'id="s"\nupstream="me/shell"\n{body}')
        return load("s")

    def test_recipe_paths_stay_inside_repo_and_store(self):
        secret = self.home / "secret"
        secret.mkdir()
        (secret / "key").write_text("k")
        for body in ('[[files]]\nfrom="../../secret"\nto="x"\n',
                     f'[[files]]\nfrom="{secret}"\nto="x"\n',
                     '[[files]]\nfrom="qml"\nto="../../escape"\n',
                     '[[files]]\nfrom="qml"\nto="/tmp/escape"\n',
                     '[hypr]\nformat="lua"\nfrom="../.."\n',
                     '[hypr]\nbase="../../x"\n',
                     '[hypr]\nformat="lua"\nfrom="qml"\nensure_files=["../../../escaped.lua"]\n',
                     '[[links]]\npath="../../../evil"\ntarget="/etc/passwd"\n',
                     'patches=["../../../../etc/passwd"]\n'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                stage.stage(self.write(body))
        self.assertFalse((self.home / "escape").exists())
        self.assertFalse(list(self.home.rglob("escaped.lua")))
        self.assertFalse(list(paths.STORE.rglob("key")) if paths.STORE.exists() else [])

    def test_ids_and_owned_paths_are_checked(self):
        from shellhub import recipe
        for rid in ("../x", "a/b", "", ".hidden", "a b"):
            with self.subTest(rid=rid), self.assertRaises(ValueError):
                recipe.load(rid)
        for o in ("quickshell/x", "~/.local/share/x", "~/.config/dms/plugins/Syncshell", "hypr/"):
            self.assertEqual(recipe.check_owned(o), o)
        for o in ("", ".", "..", "~/", "~/.", "~/.config", "~/.local", "~/.local/share", "~/.cache",
                  "/etc", "a/../b", "a//b", "shell-hub", "shell-hub/profiles/x", "~/.config/shell-hub"):
            with self.subTest(owned=o), self.assertRaises(ValueError):
                recipe.check_owned(o)

    def test_requires_loop_is_an_error_not_a_crash(self):
        from shellhub import recipe
        (self.home / "recipes" / "p.toml").write_text('id="p"\nrequires=["q"]\n')
        (self.home / "recipes" / "q.toml").write_text('id="q"\nrequires=["p"]\n')
        with self.assertRaises(ValueError):
            recipe.load("p").owned_paths()
        with self.assertRaises(ValueError):
            stage.stage(recipe.load("p"))           # not a RecursionError

    def test_env_values_keep_spaces_and_expansion(self):
        r = self.write('[run]\nstart=["app"]\nenv={ A = "$HOME/x:$PATH", B = "two words", '
                       'C = "", D = "q\\"t" }\n')
        cmd = r.start[0]
        self.assertTrue(cmd.endswith(" app"))
        out = subprocess.run(["sh", "-c", cmd[:-3] + "printenv A B C D"],
                             capture_output=True, text=True, env={"HOME": "/h", "PATH": "/usr/bin:/bin"}).stdout
        self.assertEqual(out, '/h/x:/usr/bin:/bin\ntwo words\n\nq"t\n')
        with self.assertRaises(ValueError):
            _ = self.write('[run]\nstart=["app"]\nenv={ "A B" = "1" }\n').start

    def test_common_hook_ignores_an_empty_xdg_config_home(self):
        import shutil
        if not shutil.which("lua"):
            self.skipTest("no lua")
        common = self.home / ".config/shell-hub/common"
        common.mkdir(parents=True)
        (common / "common.lua").write_text("io.write('loaded')\n")
        for xdg in ("", "relative/dir"):
            out = subprocess.run(["lua", "-e", stage.COMMON_HOOK], capture_output=True, text=True,
                                 env={"HOME": str(self.home), "XDG_CONFIG_HOME": xdg})
            self.assertEqual(out.stdout, "loaded", out.stderr)


class CacheTest(unittest.TestCase):
    """The installer's clone cache follows the recipe's pinned commit."""

    def git(self, repo, *args):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
               "GIT_AUTHOR_EMAIL": "", "GIT_COMMITTER_EMAIL": "", "GIT_CONFIG_GLOBAL": "/dev/null"}
        return subprocess.run(["git", "-C", str(repo), "-c", "user.useConfigOnly=false", *args],
                              check=True, capture_output=True, text=True, env=env).stdout.strip()

    def test_repinned_commit_is_checked_out(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            cache = home / "cache"
            repo = cache / "me__shell"
            repo.mkdir(parents=True)
            self.git(repo, "init", "-q")
            (repo / "f").write_text("one")
            self.git(repo, "add", "f")
            self.git(repo, "commit", "-qm", "one")
            first = self.git(repo, "rev-parse", "HEAD")
            (repo / "f").write_text("two")
            self.git(repo, "commit", "-qam", "two")
            (home / "recipes").mkdir()
            (home / "recipes" / "s.toml").write_text(f'id="s"\nupstream="me/shell"\ncommit="{first[:12]}"\n')
            with mock.patch.multiple(paths, CACHE=cache, UPSTREAM=home / "upstream", RECIPES=home / "recipes"):
                got = stage.source_dir(load("s"), fetch=False)
            self.assertEqual((got / "f").read_text(), "one")
            self.assertEqual(self.git(repo, "rev-parse", "HEAD"), first)
            (home / "recipes" / "s.toml").write_text('id="s"\nupstream="me/shell"\ncommit="--orphan=x"\n')
            with mock.patch.multiple(paths, CACHE=cache, UPSTREAM=home / "upstream", RECIPES=home / "recipes"):
                with self.assertRaises(ValueError):
                    stage.source_dir(load("s"), fetch=False)


class SubmoduleTest(unittest.TestCase):
    """Only submodules the recipe copies (or links into) are needed."""

    def test_needed(self):
        from types import SimpleNamespace
        r = SimpleNamespace(files=[{"from": "quickshell"}, {"from": "dots/.config/qs"}], hypr={})
        status = ("-aaa dux-qml-common\n-bbb tests\n-ccc dots/.config/qs/shapes\n"
                  " ddd already/fetched\n")
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "quickshell").mkdir()
            os.symlink("../dux-qml-common/DCommon", repo / "quickshell" / "DCommon")
            with mock.patch.object(stage.subprocess, "run",
                                   return_value=SimpleNamespace(stdout=status)):
                self.assertEqual(stage.needed_submodules(r, repo),
                                 ["dux-qml-common", "dots/.config/qs/shapes"])


if __name__ == "__main__":
    unittest.main()
