"""Run: python3 -m unittest discover -s .github/scripts"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import check_version_bump

NF = "plugins/night-flow"


class PluginOf(unittest.TestCase):
    def test_shipped_files(self):
        for path in (
            f"{NF}/bin/night-flow",
            f"{NF}/skills/prep/SKILL.md",
            f"{NF}/hooks/guard.py",
            f"{NF}/.claude-plugin/plugin.json",
            f"{NF}/bin/test_x.py",  # a test file inside the plugin ships with it
        ):
            self.assertEqual(check_version_bump.plugin_of(path), NF, path)

    def test_not_shipped(self):
        for path in (
            "tests/night-flow/test_night_flow.py",
            "tests/night-flow/fakes.py",
            f"{NF}/README.md",
            "plugins/README.md",
            "README.md",
            ".github/workflows/ci.yml",
            "bench/setup.py",
            "",
        ):
            self.assertIsNone(check_version_bump.plugin_of(path), path)

    def test_only_the_top_readme_is_skipped(self):
        self.assertEqual(check_version_bump.plugin_of(f"{NF}/skills/prep/README.md"), NF)


class Problems(unittest.TestCase):
    """Against a real git repo: base is the first commit, HEAD the change."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.git("init", "-q", "-b", "main")
        self.write(f"{NF}/bin/night-flow", "v1\n")
        self.write(f"{NF}/README.md", "docs\n")
        self.write("tests/night-flow/test_night_flow.py", "tests\n")
        self.write_version("0.3.0")
        self.commit("base")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        cmd = ["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*cmd, "-c", "commit.gpgsign=false", *args], check=True)

    def write(self, rel, text):
        path = Path(self.repo, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def write_version(self, v):
        self.write(f"{NF}/.claude-plugin/plugin.json", json.dumps({"name": "nf", "version": v}))

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)

    def check(self):
        return check_version_bump.problems("main", self.repo)

    def branch(self):
        self.git("checkout", "-q", "-b", "pr")

    def change(self, *, script=False, readme=False, tests=False, version=None):
        self.branch()
        if script:
            self.write(f"{NF}/bin/night-flow", "v2\n")
        if readme:
            self.write(f"{NF}/README.md", "more docs\n")
        if tests:
            self.write("tests/night-flow/test_night_flow.py", "more tests\n")
        if version:
            self.write_version(version)
        self.commit("change")

    def test_script_change_without_bump_fails_and_says_bump(self):
        self.change(script=True)
        [msg] = self.check()
        self.assertIn(NF, msg)
        self.assertIn("0.3.0", msg)
        self.assertIn("Bump", msg)

    def test_script_change_with_bump_passes(self):
        self.change(script=True, version="0.3.1")
        self.assertEqual(self.check(), [])

    def test_readme_and_tests_only_pass(self):
        self.change(readme=True, tests=True)
        self.assertEqual(self.check(), [])

    def test_no_change_passes(self):
        self.change()
        self.assertEqual(self.check(), [])

    def test_deleted_shipped_file_counts(self):
        self.branch()
        self.git("rm", "-q", f"{NF}/bin/night-flow")
        self.commit("delete")
        self.assertEqual(len(self.check()), 1)

    def test_moving_a_file_out_of_the_plugin_counts(self):
        self.branch()
        Path(self.repo, "bench").mkdir()
        self.git("mv", f"{NF}/bin/night-flow", "bench/night-flow")
        self.commit("move")
        self.assertEqual(len(self.check()), 1)

    def test_new_plugin_without_manifest_on_base_passes(self):
        self.branch()
        self.write("plugins/other/bin/x", "x\n")
        self.write("plugins/other/.claude-plugin/plugin.json", '{"version": "0.1.0"}')
        self.commit("new plugin")
        self.assertEqual(self.check(), [])

    def move_main_on(self):
        self.git("checkout", "-q", "main")
        self.write(f"{NF}/skills/x.md", "fixed on main\n")
        self.write_version("0.3.1")
        self.commit("main moves on")
        self.git("checkout", "-q", "pr")

    def test_base_moving_on_does_not_count(self):
        self.change(readme=True)
        self.move_main_on()
        self.assertEqual(self.check(), [])

    def test_main_bumping_meanwhile_does_not_cover_the_branch(self):
        self.change(script=True)
        self.move_main_on()
        self.assertEqual(len(self.check()), 1)


if __name__ == "__main__":
    unittest.main()
