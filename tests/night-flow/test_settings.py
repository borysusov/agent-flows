"""This repo's settings: the per-repo file under ~/.night-flow, its defaults, and `night-flow
config`."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_github import FakeGitHub
from fake_repo import git
from fakes import nf, queue_night


class LaptopConfig(unittest.TestCase):
    """#203: settings come from the defaults, what night-flow detects and this repo's file under
    ~/.night-flow. A committed .night-flow.json and the laptop-wide
    ~/.night-flow/config.json are ignored, and `config` and `check` name them. A fake repo and
    a fake home."""

    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.top, self.home = root / "repo", root / "home"
        self.top.mkdir()
        self.laptop = self.home / ".night-flow" / "config.json"
        self.laptop.parent.mkdir(parents=True)
        self.mine = self.home / ".night-flow" / "o-app" / "config.json"

    def write(self, repo=None, laptop=None, mine=None):
        """Each argument a dict (written as JSON), or str or bytes (written as is); None writes
        no file. `mine` is this repo's file under ~/.night-flow."""
        self.mine.parent.mkdir(parents=True, exist_ok=True)
        for path, data in (
            (self.top / ".night-flow.json", repo),
            (self.laptop, laptop),
            (self.mine, mine),
        ):
            if isinstance(data, bytes):
                path.write_bytes(data)
            elif data is not None:
                path.write_text(data if isinstance(data, str) else json.dumps(data))

    def load(self, ruleset=()):
        return nf.load_config(self.top, self.home, "o/app", ruleset)

    def refused(self):
        """The one line a wrong file stops the night with."""
        with self.assertRaises(SystemExit) as e:
            self.load()
        return str(e.exception.code)

    def test_no_file_at_all_is_the_defaults(self):
        self.assertEqual(self.load(), (nf.DEFAULTS, dict.fromkeys(nf.DEFAULTS, "default")))

    def test_the_repo_and_laptop_files_are_not_read(self):
        defaults = self.load()
        for repo, laptop in (
            ({"maxFixTries": 3, "setup": "make", "requiredChecks": ["x"]}, {"model": "m"}),
            ("{", b"\xff"),  # unreadable: ignored all the same, nothing stops
            ({"maxFixTries": -1}, {"kap": 3, "setup": "npm ci"}),  # wrong values or keys
        ):
            self.write(repo=repo, laptop=laptop)
            self.assertEqual(self.load(), defaults, (repo, laptop))

    def test_config_warns_about_each_ignored_file_by_name(self):
        self.write(repo={"maxFixTries": 3}, laptop={"maxFixTries": 4})
        out = self.config("config")
        warned = [x for x in out.splitlines() if x.startswith("WARNING: ")]
        self.assertEqual(len(warned), 2, out)
        for path, line in zip((self.top / ".night-flow.json", self.laptop), warned):
            self.assertIn(str(path), line)
            self.assertIn("ignored", line)
            self.assertIn(str(self.mine), line)
            self.assertIn("night-flow config --v1 set", line)
        self.assertNotIn("(repo)", out)
        self.assertNotIn("(laptop)", out)
        self.laptop.unlink()
        (self.top / ".night-flow.json").unlink()
        self.assertNotIn("WARNING", self.config("config"))

    def test_the_printout_names_every_setting_and_its_source(self):
        self.write(mine={"model": "m"})
        (self.top / "package-lock.json").write_text("{}")
        lines = nf.settings_lines(*self.load(), "o/app")
        self.assertIn(
            "default < detected (ruleset, lockfile) < per-repo ~/.night-flow/o-app/config.json",
            lines[0],
        )
        self.assertIn("requiredChecks from all of them", lines[0])  # they add up
        self.assertNotIn(".night-flow.json", lines[0])
        body = {line.split()[0]: line for line in lines[1:]}
        self.assertEqual(  # #263: the settings left
            list(body),
            ["model", "maxBudgetUsd", "maxFixTries", "requiredChecks", "setup", "envFiles"],
        )
        self.assertTrue(body["model"].endswith('"m"  (per-repo)'), body["model"])
        self.assertTrue(body["setup"].endswith('"npm ci"  (package-lock.json)'), body["setup"])
        self.assertTrue(body["maxFixTries"].endswith("2  (default)"), body["maxFixTries"])

    def test_a_requirements_repo_whose_tests_run_with_pytest_gets_pytest_in_its_venv(self):
        # #224: requirements.txt often leaves pytest out, so the tests failed in a worktree
        (self.top / "requirements.txt").write_text("requests\n")
        (self.top / "pytest.ini").write_text("[pytest]\n")
        (self.top / "tests").mkdir()
        out = self.config("config")
        self.assertIn(
            'setup           "python3 -m venv .venv && .venv/bin/pip install -r requirements.txt '
            'pytest"  (requirements.txt)',
            out,
        )

    def test_a_requirements_repo_with_only_pytest_style_tests_gets_pytest_in_its_venv(self):
        # #240: no pytest config, but tests/test_*.py files mean pytest runs them
        (self.top / "requirements.txt").write_text("requests\n")
        (self.top / "tests").mkdir()
        (self.top / "tests" / "test_x.py").write_text("def test_x():\n    pass\n")
        out = self.config("config")
        self.assertIn(
            'setup           "python3 -m venv .venv && .venv/bin/pip install -r requirements.txt '
            'pytest"  (requirements.txt)',
            out,
        )

    def test_a_requirements_repo_with_an_empty_tests_folder_gets_no_pytest(self):
        (self.top / "requirements.txt").write_text("requests\n")
        (self.top / "test").mkdir()
        (self.top / "test" / "helpers.py").write_text("")
        out = self.config("config")
        self.assertIn(
            'setup           "python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"'
            "  (requirements.txt)",
            out,
        )

    def config(self, *args, rules=("test",)):
        """`night-flow <args>` on the fake repo and home, GitHub's ruleset requiring `rules`;
        return what it prints."""
        checks = [{"context": r} for r in rules]
        ruleset = [
            {"type": "required_status_checks", "parameters": {"required_status_checks": checks}}
        ]
        github = FakeGitHub(
            {"repo view": {"nameWithOwner": "o/app"}, "api repos/o/app/rules/branches/": ruleset}
        )
        out = io.StringIO()
        with (
            mock.patch.object(nf.worktrees, "need_repo"),
            mock.patch.object(nf.worktrees, "repo_top", lambda: self.top),
            mock.patch.object(nf.Path, "home", lambda: self.home),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(nf.command(["night-flow", *args], github), 0)
        return out.getvalue()

    def test_this_repos_file_under_home_holds_any_setting(self):
        self.write(mine={"model": "m", "maxFixTries": 1, "setup": "make"})
        (self.top / "package-lock.json").write_text("{}")
        cfg, sources = self.load()
        got = {k: (cfg[k], sources[k]) for k in ("model", "maxFixTries", "setup")}
        self.assertEqual(
            got,
            {
                "model": ("m", "per-repo"),
                "maxFixTries": (1, "per-repo"),
                "setup": ("make", "per-repo"),
            },
        )

    def test_a_wrong_per_repo_file_is_refused_with_its_path(self):
        self.write(mine={"requiredChecks": "test"})
        line = self.refused()
        self.assertIn(str(self.mine), line)
        self.assertIn('"requiredChecks" must be a list', line)

    def test_required_checks_from_the_ruleset_and_the_file_together(self):
        cfg, sources = self.load(ruleset=["test", "lint"])
        self.assertEqual(
            (cfg["requiredChecks"], sources["requiredChecks"]), (["lint", "test"], "ruleset")
        )
        cfg, sources = self.load()
        self.assertEqual((cfg["requiredChecks"], sources["requiredChecks"]), (None, "default"))
        self.write(mine={"requiredChecks": ["test"]})
        cfg, sources = self.load()
        self.assertEqual((cfg["requiredChecks"], sources["requiredChecks"]), (["test"], "per-repo"))
        # GitHub refuses a merge without the ruleset's checks: the file's list adds to them
        self.write(mine={"requiredChecks": ["e2e", "test"]})
        cfg, sources = self.load(ruleset=["test", "lint"])
        self.assertEqual(
            (cfg["requiredChecks"], sources["requiredChecks"]),
            (["e2e", "lint", "test"], "ruleset, per-repo"),
        )
        self.write(mine={"requiredChecks": None})
        cfg, sources = self.load(ruleset=["lint"])
        self.assertEqual((cfg["requiredChecks"], sources["requiredChecks"]), (["lint"], "ruleset"))

    def test_setup_from_the_lockfile(self):
        self.assertEqual(self.load()[0]["setup"], "")
        for name, cmd in (
            ("yarn.lock", "yarn install --frozen-lockfile"),
            ("package-lock.json", "npm ci"),
            ("pnpm-lock.yaml", "pnpm install"),  # the first in LOCKFILES wins
        ):
            (self.top / name).write_text("")
            cfg, sources = self.load()
            self.assertEqual((cfg["setup"], sources["setup"]), (cmd, name))
        self.write(mine={"setup": ""})  # a file's value wins, even an empty one
        self.assertEqual(self.load()[1]["setup"], "per-repo")

    def test_config_set_writes_this_repos_file_and_checks_the_value(self):
        self.write()
        out = self.config("config", "set", "model", "m")
        self.assertEqual(out, f'set model to "m" in {self.mine}\n')
        self.config("config", "set", "maxBudgetUsd", "3")
        self.config("config", "set", "maxFixTries", "1")
        self.assertEqual(
            json.loads(self.mine.read_text()),
            {"model": "m", "maxBudgetUsd": 3, "maxFixTries": 1},
        )
        self.config("config", "set", "maxBudgetUsd", "null")
        self.assertNotIn("maxBudgetUsd", json.loads(self.mine.read_text()))
        for bad, why in (
            (["kap", "3"], "unknown setting"),
            (["calmCheck", "false"], "no longer a setting"),  # #201, #204
            (["cap", "1"], "no longer a setting"),  # #263
            (["maxFixTries", "-1"], '"maxFixTries" must be'),
        ):
            with self.assertRaises(SystemExit) as e:
                self.config("config", "set", *bad)
            self.assertIn(why, str(e.exception.code))
        self.assertEqual(set(json.loads(self.mine.read_text())), {"model", "maxFixTries"})
        self.assertFalse((self.top / ".night-flow.json").exists())  # nothing in the repo

    DROPPED = (  # #204: each dropped key, and a word of what to do instead
        ("testWriter", "night-flow:tests-off"),
        ("maxTicketFixes", "twice maxFixTries"),
        ("models", "night-flow:model-sonnet"),
        ("assetsBranch", "night folder"),
        ("calmCheck", "solo"),
        ("calmWaitMinutes", "solo"),
        ("gates", "put the check in CI"),
        ("attribution", "night-flow's own line"),
        ("label", "night-flow:tonight"),
        ("portEnv", "agents start no servers"),
        ("ticketReview", "every ticket is reviewed"),
        ("copyFiles", "envFiles"),
        ("deadline", "running ones finish"),
        ("cap", "--cap"),
    )

    def test_a_dropped_key_in_the_per_repo_file_stops_with_its_replacement(self):
        for key, instead in self.DROPPED:
            self.write(mine={"maxFixTries": 2, key: False})
            for line in (self.refused(), self.config_refused("config")):
                self.assertIn(str(self.mine), line, key)
                self.assertIn(f'"{key}" is no longer a setting', line)
                self.assertIn(instead, line, key)
                self.assertIn(f"night-flow config --v1 set {key} null", line)
            self.mine.unlink()

    def test_config_set_removes_a_dropped_key_and_refuses_to_set_one(self):
        self.write(mine={"models": {"build": "m"}, "testWriter": False, "maxFixTries": 1})
        self.config("config", "set", "models", "null")
        out = self.config("config", "set", "testWriter", "null")
        self.assertEqual(out, f"removed testWriter from {self.mine}\n")
        self.assertEqual(json.loads(self.mine.read_text()), {"maxFixTries": 1})
        self.assertEqual(self.load()[0]["maxFixTries"], 1)
        line = self.config_refused("config", "set", "maxTicketFixes", "4")
        self.assertIn('"maxTicketFixes" is no longer a setting', line)
        self.assertIn("twice maxFixTries", line)

    def config_refused(self, *args):
        """The one line `night-flow <args>` exits with."""
        with self.assertRaises(SystemExit) as e:
            self.config(*args)
        return str(e.exception.code)

    def test_nights_ignore_the_repos_config_file(self):
        root = self.home / ".night-flow" / "o-app"
        for name in ("2026-12-05", "2026-12-06"):
            (root / name).mkdir(parents=True)
        self.write(mine={"maxFixTries": 1})
        self.assertEqual(nf.night_names(root), ["2026-12-05", "2026-12-06"])

    def test_start_logs_the_settings_and_config_prints_them(self):
        cfg, sources = self.load()
        n = queue_night([], cfg=cfg, sources=sources)
        logged = []
        n.say.log = lambda msg, terminal=True, kind=None: logged.append(msg)
        with mock.patch.object(nf.end_report, "render_report", lambda state: ""):
            nf.Night(n).run()
        settings = nf.settings_lines(cfg, sources, n.of.repo)
        self.assertEqual([x for x in logged if x in settings], settings)
        self.write(mine={"maxFixTries": 6})
        (self.top / "package-lock.json").write_text("{}")
        out = self.config("config")
        self.assertEqual(
            out,
            "\n".join(nf.settings_lines(*self.load(ruleset=["test"]), "o/app")) + "\n",
        )
        self.assertIn("(per-repo)", out)
        self.assertIn('requiredChecks  ["test"]  (ruleset)', out)
        self.assertIn('setup           "npm ci"  (package-lock.json)', out)


class ARepoToTrackIn(unittest.TestCase):
    """A fresh git repo, with `track` to commit-stage files in it."""

    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        git("init", "-q", cwd=self.top)

    def track(self, *names):
        for name in names:
            (self.top / name).parent.mkdir(parents=True, exist_ok=True)
            (self.top / name).write_text("{}")
        git("add", "-A", cwd=self.top)


class OtherLockfilesAtTheRoot(ARepoToTrackIn):
    """#360: `setup` comes from the first lockfile at the root; `night-flow config` also names the
    others there, each with its install, so prep can propose a `setup` that chains them."""

    def config(self):
        github = FakeGitHub({"repo view": {"nameWithOwner": "o/app"}})
        out = io.StringIO()
        with (
            mock.patch.object(nf.worktrees, "need_repo"),
            mock.patch.object(nf.worktrees, "repo_top", lambda: self.top),
            mock.patch.object(nf.Path, "home", lambda: Path(tempfile.mkdtemp())),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(nf.command(["night-flow", "config"], github), 0)
        return out.getvalue().splitlines()

    def test_node_and_python_at_the_root_both_named(self):
        self.track("package-lock.json", "pyproject.toml")
        out = self.config()
        self.assertIn('  setup           "npm ci"  (package-lock.json)', out)
        self.assertEqual(
            out[-2:],
            [
                nf.ROOT_HEADER,
                "  pyproject.toml -> python3 -m venv .venv && .venv/bin/pip install -e .",
            ],
        )

    def test_one_lockfile_at_the_root_adds_no_lines(self):
        self.track("package-lock.json")
        out = self.config()
        self.assertTrue(out[-1].startswith(f"  {list(nf.DEFAULTS)[-1]} "), out[-1])

    def test_a_python_lock_and_its_pyproject_are_one_project_not_two(self):
        self.track("uv.lock", "pyproject.toml", "requirements.txt")
        out = self.config()
        self.assertIn('  setup           "uv sync"  (uv.lock)', out)
        self.assertNotIn(nf.ROOT_HEADER, out)

    def test_only_the_first_of_each_kind_at_the_root(self):
        self.track("yarn.lock", "package-lock.json", "poetry.lock", "pyproject.toml")
        self.assertEqual(self.config()[-2:], [nf.ROOT_HEADER, "  poetry.lock -> poetry install"])

    def test_below_the_root_still_listed_and_root_ones_not_among_them(self):
        self.track("package-lock.json", "uv.lock", "web/yarn.lock")
        self.assertEqual(
            self.config()[-4:],
            [
                nf.ROOT_HEADER,
                "  uv.lock -> uv sync",
                nf.BELOW_HEADER,
                "  web: yarn.lock -> yarn install --frozen-lockfile",
            ],
        )


class LockfilesBelowTheRoot(ARepoToTrackIn):
    """#294: `night-flow config` names the lockfiles git tracks below the repo's root, each with
    its folder and install, from the one LOCKFILES list, so prep can propose a monorepo setup."""

    def test_python_and_node_lockfiles_in_subfolders_with_their_folders(self):
        self.track("api/requirements.txt", "web/package-lock.json")
        self.assertEqual(
            nf.lockfiles_below(self.top),
            [
                nf.Lockfile(
                    "api",
                    "requirements.txt",
                    "python3 -m venv .venv && .venv/bin/pip install -r requirements.txt",
                ),
                nf.Lockfile("web", "package-lock.json", "npm ci"),
            ],
        )

    def test_a_pyproject_in_a_subfolder(self):
        self.track("pkg/pyproject.toml")
        self.assertEqual(
            nf.lockfiles_below(self.top),
            [("pkg", "pyproject.toml", "python3 -m venv .venv && .venv/bin/pip install -e .")],
        )

    def test_root_lockfiles_and_untracked_ones_are_left_out(self):
        self.track("package-lock.json", "requirements.txt", "a/b/uv.lock")
        (self.top / "c").mkdir()
        (self.top / "c" / "yarn.lock").write_text("")  # not tracked: not a lockfile of the repo
        self.assertEqual(nf.lockfiles_below(self.top), [("a/b", "uv.lock", "uv sync")])

    def test_only_a_file_named_like_the_pattern_matches_not_one_in_a_folder_named_so(self):
        # `requirements/dev.txt` is no requirements*.txt: its folder's name matched the glob
        self.track("api/requirements/dev.txt", "web/requirements-dev.txt")
        self.assertEqual(
            [x[:2] for x in nf.lockfiles_below(self.top)], [("web", "requirements-dev.txt")]
        )

    def test_none_outside_a_git_repo(self):
        self.assertEqual(nf.lockfiles_below(Path(tempfile.mkdtemp())), [])

    def test_only_the_first_of_each_kind_in_a_folder_as_at_the_root(self):
        # a Python lock and its pyproject.toml are one project, as at the root (#360)
        self.track("web/uv.lock", "web/pyproject.toml", "web/yarn.lock", "web/package-lock.json")
        self.assertEqual(
            nf.lockfiles_below(self.top),
            [
                nf.Lockfile("web", "package-lock.json", "npm ci"),
                nf.Lockfile("web", "uv.lock", "uv sync"),
            ],
        )

    def test_the_root_s_lockfiles_have_the_same_shape_with_no_folder(self):
        self.track("uv.lock")
        self.assertEqual(nf.root_lockfiles(self.top), [nf.Lockfile("", "uv.lock", "uv sync")])

    def test_config_prints_them_after_the_settings(self):
        self.track("api/requirements.txt", "web/package-lock.json")
        github = FakeGitHub({"repo view": {"nameWithOwner": "o/app"}})
        out = io.StringIO()
        with (
            mock.patch.object(nf.worktrees, "need_repo"),
            mock.patch.object(nf.worktrees, "repo_top", lambda: self.top),
            mock.patch.object(nf.Path, "home", lambda: Path(tempfile.mkdtemp())),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(nf.command(["night-flow", "config"], github), 0)
        tail = out.getvalue().splitlines()[-3:]
        self.assertEqual(tail[0], nf.BELOW_HEADER)
        self.assertEqual(
            tail[1:],
            [
                "  api: requirements.txt -> python3 -m venv .venv && .venv/bin/pip install "
                "-r requirements.txt",
                "  web: package-lock.json -> npm ci",
            ],
        )


class EnvFiles(unittest.TestCase):
    """#419: envFiles names the git-ignored files copied into each worktree, inside the repo."""

    def test_it_is_a_list_of_paths_inside_the_repo(self):
        for good in ([], [".env.test"], ["web/.env", ".env.local"]):
            self.assertIsNone(nf.config_error({**nf.DEFAULTS, "envFiles": good}), good)
        for bad in (".env", [""], [1], None, ["/etc/passwd"], ["../.env"], ["web/../../.env"]):
            self.assertIsNotNone(nf.config_error({**nf.DEFAULTS, "envFiles": bad}), bad)

    def test_the_dropped_copy_files_points_at_it(self):
        self.assertIn('"envFiles"', nf.dropped_error("copyFiles"))


if __name__ == "__main__":
    unittest.main()
