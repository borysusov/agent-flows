"""A night's worktrees: opening and closing them, and what a command inside runs with."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_repo import commit, git, identity
from fakes import fix_night, nf


class WorktreeFiles(unittest.TestCase):
    """#116: a worktree gets the git-ignored files its tests need, and a Python repo's worktree
    runs with its own venv and its own code, never the owner's."""

    def setUp(self):
        identity(self)
        root = Path(tempfile.mkdtemp())
        self.top, self.wt = root / "app", root / "wt"
        git("init", "-q", "-b", "main", str(self.top), cwd=root)
        ignore = ".env.local\nweb/.env\nlocal.json\n"
        commit(self.top, {".gitignore": ignore, "app.py": "x = 1\n"}, "base")
        git("worktree", "add", "-q", "--detach", str(self.wt), cwd=self.top)
        (self.top / ".env.local").write_text("TOKEN=test\n")
        (self.top / "web").mkdir()
        (self.top / "web" / ".env").write_text("WEB=1\n")
        (self.top / "local.json").write_text("{}\n")
        (self.top / ".env.example").write_text("untracked, not ignored\n")

    def night(self, **cfg):
        n = fix_night(**cfg)
        top = mock.patch.object(nf.worktrees, "repo_top", lambda: self.top)
        top.start()
        self.addCleanup(top.stop)
        return n

    def run_setup(self, **cfg):
        n = self.night(**cfg)
        logged = []
        n.agent_runs.say.log = lambda msg, *a, **k: logged.append(msg)
        self.assertIsNone(nf.run_setup(self.wt, n.of, n.view, n.agent_runs, n.stops))
        self.assertEqual(git("status", "--porcelain", cwd=self.wt), "")  # nothing to commit
        return logged

    def test_a_new_worktree_gets_no_local_env_file_by_default(self):
        # #419: a local env file may hold real secrets or point at real data
        self.assertEqual(nf.DEFAULTS["envFiles"], [])
        self.assertEqual(self.run_setup(), [])
        for name in (".env.local", "web/.env", "local.json", ".env.example"):
            self.assertFalse((self.wt / name).exists(), name)

    def test_a_named_env_file_is_copied_and_logged(self):
        # #263, #419: the repo names the git-ignored env files its tests need
        logged = self.run_setup(envFiles=["web/.env"])
        self.assertEqual((self.wt / "web" / ".env").read_text(), "WEB=1\n")
        self.assertFalse((self.wt / ".env.local").exists())
        self.assertEqual(logged, ["copied web/.env into the worktree (envFiles)"])

    def test_a_named_file_git_does_not_ignore_or_that_is_missing_is_not_copied(self):
        # not ignored: it could be committed
        logged = self.run_setup(envFiles=[".env.example", ".env.missing"])
        self.assertFalse((self.wt / ".env.example").exists())
        self.assertEqual(
            logged,
            [
                "envFiles names .env.example, not a git-ignored file in the checkout: not copied",
                "envFiles names .env.missing, not a git-ignored file in the checkout: not copied",
            ],
        )

    def test_python_setup_from_its_lockfile(self):
        venv = "python3 -m venv .venv && .venv/bin/pip install"
        cases = [
            ({"uv.lock": ""}, ("uv sync", "uv.lock")),
            ({"poetry.lock": ""}, ("poetry install", "poetry.lock")),
            ({"requirements.txt": ""}, (f"{venv} -r requirements.txt", "requirements.txt")),
            (
                {"requirements.txt": "", "requirements-dev.txt": ""},
                (
                    f"{venv} -r requirements-dev.txt -r requirements.txt",
                    "requirements-dev.txt, requirements.txt",
                ),
            ),
            ({"pyproject.toml": ""}, (f"{venv} -e .", "pyproject.toml")),
            # #181: the dev extra, or pytest when it runs the tests
            (
                {"pyproject.toml": '[project.optional-dependencies]\ndev = ["pytest"]\n'},
                (f"{venv} -e '.[dev]'", "pyproject.toml"),
            ),
            (
                {"pyproject.toml": "[project]\n", "tests/test_a.py": ""},
                (f"{venv} -e . pytest", "pyproject.toml"),
            ),
            ({"package-lock.json": "", "uv.lock": ""}, ("npm ci", "package-lock.json")),
            ({"setup.cfg": ""}, None),
        ]
        for files, want in cases:
            top = Path(tempfile.mkdtemp())
            for name, text in files.items():
                (top / name).parent.mkdir(exist_ok=True)
                (top / name).write_text(text)
            found = nf.root_lockfiles(top)
            got = (found[0].install, found[0].names) if found else None
            self.assertEqual(got, want, files)

    def test_config_shows_the_python_setup_with_its_source(self):
        top, home = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        (top / "requirements.txt").write_text("")
        cfg, sources = nf.load_config(top, home, "o/app")
        lines = nf.settings_lines(cfg, sources, "o/app")
        setup = [x for x in lines if x.strip().startswith("setup ")]
        self.assertIn(".venv/bin/pip install -r requirements.txt", setup[0])
        self.assertTrue(setup[0].endswith("(requirements.txt)"), setup)

    def test_a_python_worktree_imports_its_own_code_not_the_checkout_s(self):
        commit(
            self.top, {"requirements.txt": "", "tests/show.py": "import app\nprint(app.x)\n"}, "py"
        )
        git("checkout", "-q", "--detach", git("rev-parse", "HEAD", cwd=self.top), cwd=self.wt)
        (self.wt / "app.py").write_text("x = 'worktree'\n")
        # the owner's venv has the main checkout installed, as `pip install -e .` leaves it
        owner = Path(tempfile.mkdtemp()) / "owner"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(owner)], check=True)
        site = next(owner.glob("lib/python*/site-packages"))
        (site / "checkout.pth").write_text(f"{self.top}\n")
        path = os.pathsep.join([str(owner / "bin"), os.environ["PATH"]])
        mine = {"VIRTUAL_ENV": str(owner), "PATH": path}

        def show(env):
            env = {k: v for k, v in {**os.environ, **env}.items() if v is not None}
            cmd = ["python", "tests/show.py"]
            r = subprocess.run(
                cmd, check=False, cwd=self.wt, env=env, capture_output=True, text=True
            )
            return r.stdout.strip() or r.stderr.strip()[-200:]

        self.assertEqual(show(mine), "1")  # the bug: the owner's venv imports the checkout
        here = os.getcwd()
        os.chdir(self.top)
        self.addCleanup(os.chdir, here)
        nf.exclude_worktree_extras()  # as every night does: .night-flow/ and .venv/ stay out of git
        n = self.night()
        n.of.cfg["setup"] = nf.root_lockfiles(self.top)[0].install
        with mock.patch.dict(os.environ, mine):
            self.assertIsNone(nf.run_setup(self.wt, n.of, n.view, n.agent_runs, n.stops))
            env = nf.worktree_env(self.wt)
        self.assertTrue((self.wt / ".venv" / "bin" / "python").exists())
        self.assertEqual(env["VIRTUAL_ENV"], str(self.wt / ".venv"))
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertNotIn(str(owner / "bin"), env["PATH"].split(os.pathsep))
        self.assertEqual(show({**mine, **env}), "worktree")
        self.assertEqual(git("status", "--porcelain", cwd=self.wt), "M app.py")  # .venv ignored

    def test_a_subfolder_venv_is_git_excluded(self):
        # #361: a monorepo setup makes api/.venv; an agent must not be able to commit it
        here = os.getcwd()
        os.chdir(self.top)
        self.addCleanup(os.chdir, here)
        nf.exclude_worktree_extras()
        (self.wt / "api" / ".venv" / "bin").mkdir(parents=True)
        (self.wt / "api" / ".venv" / "bin" / "python").write_text("")
        self.assertEqual(git("status", "--porcelain", cwd=self.wt), "")

    def test_a_subfolder_venv_s_bin_is_on_path_after_the_root_venv(self):
        # #361: the root venv first, then each <folder>/.venv/bin, then the rest of PATH
        for venv in (".venv", "api/.venv", "web/.venv"):
            (self.wt / venv / "bin").mkdir(parents=True)
            (self.wt / venv / "bin" / "python").write_text("")
        env = nf.worktree_env(self.wt, {"PATH": "/usr/bin"})
        bins = [str(self.wt / v / "bin") for v in (".venv", "api/.venv", "web/.venv")]
        self.assertEqual(env["PATH"].split(os.pathsep), [*bins, "/usr/bin"])
        self.assertEqual(env["VIRTUAL_ENV"], str(self.wt / ".venv"))

    def test_only_a_subfolder_venv_is_on_path_without_being_the_active_venv(self):
        for venv in ("api/.venv", "half/.venv", ".night-flow/.venv"):
            (self.wt / venv / "bin").mkdir(parents=True)
        for venv in ("api/.venv", ".night-flow/.venv"):  # half/: a setup that stopped midway
            (self.wt / venv / "bin" / "python").write_text("")
        env = nf.worktree_env(self.wt, {"PATH": "/usr/bin"})
        self.assertEqual(
            env,
            {
                "VIRTUAL_ENV": None,
                "PATH": os.pathsep.join([str(self.wt / "api" / ".venv" / "bin"), "/usr/bin"]),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )

    def test_without_a_venv_the_owner_s_is_still_left_out(self):
        env = nf.worktree_env(self.wt, {"VIRTUAL_ENV": "/o/venv", "PATH": "/o/venv/bin:/usr/bin"})
        self.assertEqual(
            env, {"VIRTUAL_ENV": None, "PATH": "/usr/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        )


class OpenAndClose(unittest.TestCase):
    """#142: one open and one close for worktrees."""

    def repo(self):
        """A real repo with one commit, as the current folder; return the night's wt/ root."""
        identity(self)
        repo = Path(tempfile.mkdtemp()) / "app"
        repo.mkdir()
        git("init", "-q", "-b", "main", cwd=repo)
        commit(repo, {"a.txt": "a\n"}, "base")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(repo)
        return Path(tempfile.mkdtemp()) / "wt"

    def test_a_leftover_folder_doesnt_stop_a_ticket_or_the_review_worktree(self):
        root = self.repo()
        for name, add in (("7", ("-B", "ticket/7-x", "main")), ("review", ("--detach", "main"))):
            wt = root / name
            (wt / "node_modules").mkdir(parents=True)  # an earlier run's, unknown to git
            nf.open_worktree(wt, root, *add)
            self.assertEqual((wt / "a.txt").read_text(), "a\n")
            self.assertFalse((wt / "node_modules").exists())
            nf.close_worktree(wt, root)
            self.assertFalse(wt.exists())
        self.assertNotIn(str(root), git("worktree", "list", cwd=Path.cwd()))

    def test_closing_touches_nothing_outside_the_nights_own_wt(self):
        root = self.repo()
        linked = Path(tempfile.mkdtemp()) / "linked"  # a linked worktree, like a session's own
        git("worktree", "add", "-q", "--detach", str(linked), "main", cwd=Path.cwd())
        elsewhere = Path(tempfile.mkdtemp()) / "wt" / "7"  # a wt/ folder, but not this night's
        (elsewhere / "src").mkdir(parents=True)
        for path in (Path("."), linked, elsewhere, root, root / ".." / "x"):
            nf.close_worktree(path, root)
        self.assertTrue((Path.cwd() / "a.txt").exists())
        self.assertTrue((linked / "a.txt").exists())
        self.assertIn(str(linked.resolve()), git("worktree", "list", cwd=Path.cwd()))
        self.assertTrue((elsewhere / "src").is_dir())
        os.chdir(linked)  # "." is now the linked worktree itself
        nf.close_worktree(Path("."), root)
        self.assertTrue((linked / "a.txt").exists())
        with self.assertRaises(RuntimeError):
            nf.open_worktree(Path("."), root, "--detach", "main")


if __name__ == "__main__":
    unittest.main()
