"""The new code's settings: five keys in the repo's one file under ~/.night-flow, which a night
runs on and `night-flow config` shows and sets."""

import io
import json
import re
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from fake_night import world_of
from fake_outside import FakeOutside, night_v2
from nf import agent, cli, config, outside
from test_v2_review import FOUND, Reviews

KEYS = ("model", "maxBudgetUsd", "maxFixTries", "setup", "envFiles")


def here(test):
    """(a gateway, home, the clone) for a repo on a FakeWorld, the clone the working folder."""
    _, top, world = world_of(test, ())
    home = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, home, ignore_errors=True)
    return outside.Outside(FakeOutside(world)), home, top


def run(gate, home, *words):
    """`night-flow <words>` through the new code's command line, with no caffeinate: (exit code,
    out, err)."""
    out, err = io.StringIO(), io.StringIO()
    awake = mock.patch.object(cli, "keep_awake")
    with awake, redirect_stdout(out), redirect_stderr(err):
        code = cli.command(["night-flow", *words], gate, home)
    return code, out.getvalue(), err.getvalue()


def config_file(home):
    return home / ".night-flow" / "o-app" / "config.json"


class TheNightRunsOnTheConfig(unittest.TestCase):
    def test_every_agent_runs_on_the_configs_model_and_budget(self):
        night = night_v2(self, config={"model": "claude-sonnet-5", "maxBudgetUsd": 1.5})
        self.assertEqual(night.code, 0)
        self.assertEqual({a.model for a in night.fake.asked}, {"claude-sonnet-5"})
        self.assertEqual({a.budget for a in night.fake.asked}, {1.5})

    def test_without_a_config_agents_run_on_the_defaults(self):
        night = night_v2(self)
        self.assertEqual({a.model for a in night.fake.asked}, {"claude-opus-5-5"})
        self.assertEqual({a.budget for a in night.fake.asked}, {5})

    def test_max_fix_tries_caps_the_review_fixes(self):
        team = Reviews([FOUND])
        night = night_v2(self, team=team, config={"maxFixTries": 1})
        self.assertEqual(len(team.runs("review-fix")), 1)
        self.assertIn("the ticket review's findings stand after 1 fix tries", night.report)

    def test_a_wrong_setting_stops_the_start_before_any_agent(self):
        night = night_v2(self, config={"maxFixTries": "two"})
        self.assertEqual(night.code, 1)
        self.assertEqual(night.fake.asked, [])
        self.assertIn("night-flow can't start the night", night.lines[-1])
        self.assertIn('"maxFixTries" must be a whole number', night.lines[-1])

    def test_the_old_codes_keys_in_the_same_file_are_left_alone(self):
        night = night_v2(self, config={"requiredChecks": ["test"], "maxFixTries": 1})
        self.assertEqual(night.code, 0)


class TheReadme(unittest.TestCase):
    """The plugin's README names what the new code has: each setting, and each command."""

    def setUp(self):
        self.text = (agent.PLUGIN / "README.md").read_text(encoding="utf-8")

    def test_its_config_keys_table_has_each_key_and_no_other(self):
        table = self.text.split("### Config keys", 1)[1].split("\n#", 1)[0]
        body = [line for line in table.splitlines() if line.startswith("|")][2:]  # past the header
        rows = {line.split("|")[1].strip().strip("`") for line in body}
        self.assertEqual(rows, set(config.DEFAULTS))

    def test_it_names_each_command_and_no_other(self):
        self.assertEqual(set(re.findall(r"`night-flow ([a-z]+)", self.text)), set(cli.COMMANDS))


class ConfigCommand(unittest.TestCase):
    def test_it_shows_the_five_keys_and_the_file(self):
        gate, home, _ = here(self)
        code, out, _ = run(gate, home, "config")
        self.assertEqual(code, 0)
        self.assertIn(str(config_file(home)), out)
        for key in KEYS:
            self.assertIn(key, out)
        self.assertIn("maxFixTries   2  (default)", out)

    def test_set_writes_a_key_and_config_shows_it_set(self):
        gate, home, _ = here(self)
        code, out, _ = run(gate, home, "config", "set", "setup", "npm ci")
        self.assertEqual(code, 0)
        self.assertIn(f'setup is now "npm ci" in {config_file(home)}', out)
        self.assertEqual(json.loads(config_file(home).read_text()), {"setup": "npm ci"})
        _, out, _ = run(gate, home, "config")
        self.assertIn('setup         "npm ci"  (set)', out)

    def test_set_null_removes_a_key_and_keeps_the_others(self):
        gate, home, _ = here(self)
        config_file(home).parent.mkdir(parents=True)
        config_file(home).write_text('{"requiredChecks": ["test"], "maxFixTries": 3}')
        code, out, _ = run(gate, home, "config", "set", "maxFixTries", "null")
        self.assertEqual(code, 0)
        self.assertIn("removed maxFixTries", out)
        self.assertEqual(json.loads(config_file(home).read_text()), {"requiredChecks": ["test"]})

    def test_an_unknown_key_is_refused_naming_the_five(self):
        gate, home, _ = here(self)
        code, _, err = run(gate, home, "config", "set", "requiredChecks", "[]")
        self.assertEqual(code, 1)
        self.assertIn(", ".join(KEYS), err)
        self.assertFalse(config_file(home).exists())

    def test_a_wrong_value_is_refused_and_not_written(self):
        gate, home, _ = here(self)
        for key, value in (
            ("maxBudgetUsd", "0"),
            ("maxFixTries", "true"),
            ("model", '""'),
            ("envFiles", '["../secrets"]'),
            ("setup", "[1]"),
        ):
            code, _, err = run(gate, home, "config", "set", key, value)
            self.assertEqual(code, 1, key)
            self.assertIn(f'"{key}" must be', err)
        self.assertFalse(config_file(home).exists())


OLD_FILE = '{"maxFixTries": 1, "model": "claude-opus-5-5", "requiredChecks": ["test"]}'


class TheRepoFile(unittest.TestCase):
    """A repo's .night-flow.json (#444): reported once, with how to move its keys."""

    def test_config_says_how_to_move_the_keys_that_differ(self):
        gate, home, top = here(self)
        (top / ".night-flow.json").write_text(OLD_FILE)
        _, out, _ = run(gate, home, "config")
        self.assertIn(f"{top / '.night-flow.json'} is ignored", out)
        self.assertIn("  night-flow config set maxFixTries 1\n", out)
        self.assertNotIn("set model", out)  # the same as the config's
        self.assertNotIn("set requiredChecks", out)  # no setting of the new code
        self.assertIn("then delete .night-flow.json", out)

    def test_once_moved_config_says_nothing_of_it(self):
        gate, home, top = here(self)
        (top / ".night-flow.json").write_text(OLD_FILE)
        run(gate, home, "config", "set", "maxFixTries", "1")
        _, out, _ = run(gate, home, "config")
        self.assertNotIn(".night-flow.json", out)

    def test_a_night_reports_it_in_one_event_and_runs_on_the_config(self):
        def repo_file(world, top, fake):
            (top / ".night-flow.json").write_text(OLD_FILE)

        team = Reviews([FOUND])
        night = night_v2(self, team=team, setup=repo_file)
        said = [line for line in night.lines if ".night-flow.json" in line]
        self.assertEqual(len(said), 1)
        self.assertIn("night-flow config set maxFixTries 1", said[0])
        self.assertEqual(len(team.runs("review-fix")), 2)  # the config's default, not the file's

    def test_a_night_whose_config_has_its_keys_says_nothing_of_it(self):
        def repo_file(world, top, fake):
            (top / ".night-flow.json").write_text(OLD_FILE)

        night = night_v2(self, setup=repo_file, config={"maxFixTries": 1})
        self.assertFalse([line for line in night.lines if ".night-flow.json" in line])


if __name__ == "__main__":
    unittest.main()
