"""/night-flow:prep prepares the night the new code runs (#572): each command, setting, label and
notes line its text names is one the new code, or an agent's skill, really has."""

import re
import unittest

from fakes import PLUGIN
from nf import cli, config, github, night


def skill(name):
    return (PLUGIN / "skills" / name / "SKILL.md").read_text()


class PrepNamesOnlyWhatTheNewNightHas(unittest.TestCase):
    def setUp(self):
        self.text = skill("prep")

    def test_each_night_flow_command_is_the_new_codes(self):
        found = re.findall(r"`(?:~/\.local/bin/)?night-flow ([^`]+)`", self.text)
        self.assertTrue(found)
        self.assertNotRegex(self.text, r"--v\d")
        for words in found:
            self.assertIn(words.split()[0], cli.COMMANDS, words)

    def test_each_setting_it_writes_is_one_of_the_five(self):
        found = re.findall(r"config set (\w+)", self.text)
        self.assertLessEqual({"setup", "envFiles"}, set(found))
        self.assertLessEqual(set(found), set(config.DEFAULTS))

    def test_the_only_night_flow_labels_are_the_two_start_needs(self):
        self.assertEqual(set(re.findall(r"(?<!/)night-flow:[\w-]+", self.text)), set(github.LABELS))
        self.assertNotRegex(self.text, r"(?i)\blanes?\b")

    def test_it_makes_the_two_labels_before_it_labels_a_ticket(self):
        made = self.text.index("gh label create")
        self.assertLess(made, self.text.index(f"--add-label {github.TONIGHT}"))
        self.assertNotIn("--force", self.text)  # a label that exists stays as it is

    def test_the_lowest_versions_are_the_same_wherever_they_are_stated(self):
        pages = [self.text, (PLUGIN / "README.md").read_text()]
        pages.append((PLUGIN.parents[1] / "README.md").read_text())
        for tool in ("gh", "claude"):
            found = [re.findall(rf"`{tool}(?: --version)?` (?:is )?(\d[\d.]*\d)", p) for p in pages]
            self.assertEqual([len(x) for x in found], [1, 1, 1], tool)
            self.assertEqual(len({x[0] for x in found}), 1, found)

    def test_it_and_the_reference_name_the_tag_the_night_pushes(self):
        self.assertIn(f"`{night.START_TAG}<date>`", self.text)
        self.assertIn(f"refs/tags/{night.START_TAG}", self.text)
        self.assertIn(f"`{night.START_TAG}<date>`", (PLUGIN / "README.md").read_text())

    def test_its_notes_start_as_the_night_looks_for_them(self):
        self.assertIn(f"`{github.NOTES}`", self.text)

    def test_the_agents_skills_read_each_line_of_a_tickets_notes(self):
        self.assertIn("`## night-flow ticket notes`", self.text)
        self.assertIn("`## night-flow ticket notes`", skill("ticket-review"))
        self.assertEqual(
            re.findall(r"^ +- `(\w[\w ]*:)", self.text, re.M), ["Allowed check:", "Owner check:"]
        )
        for line in ("Allowed check:", "Owner check:"):
            for name in ("tests", "ticket"):
                self.assertIn(f"`{line}`", skill(name))

    def test_it_ends_with_the_command_that_starts_the_night(self):
        # #296: the full path, since a terminal opened before setup may not find the short one
        last = self.text[self.text.rindex("\n## ") :]
        self.assertIn("`~/.local/bin/night-flow start`", last)


if __name__ == "__main__":
    unittest.main()
