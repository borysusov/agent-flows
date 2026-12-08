"""Run: python3 -m unittest discover -s .github/scripts"""

import tempfile
import unittest
from pathlib import Path

import check_consistency as cc

GLOSSARY = """# glossary

**Night**:
One run of night-flow.
_Avoid_: run, session, batch

**Step**:
One agent's job.
_Avoid_: role, agent (when meaning the step)

**Gap**:
Something that went wrong, with no avoid list.

**Night folder**:
A night's own folder.
_Avoid_: state folder, night dir
"""


class AvoidWords(unittest.TestCase):
    def test_glossary_avoid_lists_skip_qualified_and_noisy_words(self):
        # "agent (when meaning the step)" can't be checked; run, session and role are too common
        self.assertEqual(
            cc.avoid_words(GLOSSARY),
            {"batch": "Night", "state folder": "Night folder", "night dir": "Night folder"},
        )

    def test_a_word_is_found_inside_identifiers_and_text(self):
        text = "x = 1\nclass AgentRunner:\nrunner_of = RunnerOf()\n# the Runners stop\n"
        self.assertEqual(
            cc.avoid_hits(text, ["Runner"]), [(2, "Runner"), (3, "Runner"), (4, "Runner")]
        )

    def test_a_capitalised_word_is_a_name_and_matches_only_its_case(self):
        text = "a test runner\nself.runner = AgentRunner()\n"
        self.assertEqual(cc.avoid_hits(text, ["Runner"]), [(2, "Runner")])

    def test_a_phrase_matches_across_space_underscore_and_case(self):
        text = "the state folder\nnight_dir = 1\nNightDirs\nthe night-dir\n"
        hits = cc.avoid_hits(text, ["night dir", "state folder"])
        self.assertEqual(
            hits, [(1, "state folder"), (2, "night dir"), (3, "night dir"), (4, "night dir")]
        )

    def test_a_word_inside_a_longer_word_or_split_by_punctuation_is_not_found(self):
        text = "shipperish and battery\n(head|base) branch\n"
        self.assertEqual(cc.avoid_hits(text, ["Shipper", "bat", "base branch"]), [])


class RemovedModules(unittest.TestCase):
    def test_imports_of_a_removed_module_are_found(self):
        text = "from .agents import x\nfrom . import (\n    core,\n    errors,\n)\nimport nightflow.shipping\n"
        self.assertEqual(
            cc.removed_hits(text, python=True), [(1, "agents"), (2, "errors"), (6, "shipping")]
        )

    def test_imports_from_other_packages_are_not_night_flow_modules(self):
        text = "from email import errors\nimport agents\nfrom os.errors import x\n"
        self.assertEqual(cc.removed_hits(text, python=True), [])

    def test_a_module_path_in_any_text_is_found(self):
        text = 'patch("nightflow.night_agents.go")\nsee `nightflow/errors.py`\nand shipping.py\n# was from .agents import x\n'
        self.assertEqual(
            cc.removed_hits(text, python=False),
            [(1, "night_agents"), (2, "errors"), (3, "shipping"), (4, "agents")],
        )

    def test_a_plain_english_name_is_found_only_as_a_module(self):
        text = "agents start no servers\nerrors, then shipping\nresults.errors\n"
        self.assertEqual(cc.removed_hits(text, python=False), [])

    def test_a_name_no_prose_uses_is_found_anywhere(self):
        text = "the nightfiles helper\nwith patch_all(n):\n"
        self.assertEqual(cc.removed_hits(text, python=False), [(1, "nightfiles"), (2, "patch_all")])

    def test_python_that_does_not_parse_still_gets_the_text_check(self):
        self.assertEqual(
            cc.removed_hits("def (:\nnightflow.agents\n", python=True), [(2, "agents")]
        )


class Constants(unittest.TestCase):
    def test_a_constant_in_two_modules_is_found_at_the_second(self):
        sources = {"a.py": "X = 1\nLIMIT = 30\n", "b.py": '"""Doc."""\nLIMIT = 30\n'}
        self.assertEqual(cc.constant_hits(sources), [("b.py", 2, "LIMIT also at a.py:2")])

    def test_a_constant_set_twice_in_one_module_is_found(self):
        sources = {"a.py": "LIMIT = 30\nif x:\n    LIMIT = 5\nLIMIT: int = 40\n"}
        self.assertEqual(cc.constant_hits(sources), [("a.py", 4, "LIMIT also at a.py:1")])

    def test_lower_case_and_local_names_are_not_constants(self):
        sources = {
            "a.py": "limit = 1\ndef f():\n    LIMIT = 2\n",
            "b.py": "limit = 1\nLIMIT_2 = 3\n",
        }
        self.assertEqual(cc.constant_hits(sources), [])

    def test_each_step_module_declares_the_step_contract(self):
        sources = {
            "steps/build.py": "NAME = 'build'\nDONE = ('done',)\n",
            "steps/rebase.py": "NAME = 'rebase'\nDONE = ('done',)\n",
        }
        self.assertEqual(cc.constant_hits(sources), [])

    def test_a_loop_or_an_update_is_no_definition(self):
        sources = {"a.py": "X = 1\nX += 1\nfor X in y:\n    pass\n"}
        self.assertEqual(cc.constant_hits(sources), [])

    def test_a_tuple_assignment_defines_each_name(self):
        sources = {"a.py": "A, B = 1, 2\n", "b.py": "B = 3\n"}
        self.assertEqual(cc.constant_hits(sources), [("b.py", 1, "B also at a.py:1")])


def tree(root, files):
    """Write `files` ({path under plugins/night-flow: text}) under `root`, with the glossary."""
    files = {"GLOSSARY.md": GLOSSARY, **files}
    for name, text in files.items():
        path = Path(root, "plugins/night-flow", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


class Scan(unittest.TestCase):
    def test_each_rule_reports_file_line_rule_and_text(self):
        with tempfile.TemporaryDirectory() as d:
            tree(
                d,
                {
                    "bin/nightflow/a.py": '"""The batch maker."""\nLIMIT = 3\n',
                    "bin/nightflow/steps/b.py": "LIMIT = 4\n",
                    "skills/prep/SKILL.md": "Keep the state folder.\n",
                    "bin/test_a.py": "from nightflow import agents\n",
                    "README.md": "see nightfiles\n",
                    "CHANGELOG.md": "removed nightfiles\n",
                    "bin/test_b.py": "batch = 1  # tests may say any word\n",
                },
            )
            self.assertEqual(
                cc.scan(d, known={}),
                [
                    "plugins/night-flow/README.md:1: removed-module: nightfiles",
                    "plugins/night-flow/bin/nightflow/a.py:1: avoid-word: batch (the glossary says Night)",
                    "plugins/night-flow/bin/nightflow/steps/b.py:1: constant-twice: LIMIT also at"
                    " plugins/night-flow/bin/nightflow/a.py:2",
                    "plugins/night-flow/bin/test_a.py:1: removed-module: agents",
                    "plugins/night-flow/skills/prep/SKILL.md:1: avoid-word: state folder"
                    " (the glossary says Night folder)",
                ],
            )

    def test_a_known_hit_is_left_out_until_its_issue_is_done(self):
        with tempfile.TemporaryDirectory() as d:
            tree(
                d,
                {
                    "bin/nightflow/a.py": "x = Batch()\ny = 1  # one batch\n",
                    "bin/nightflow/c.py": "batch\n",
                },
            )
            known = {("plugins/night-flow/bin/nightflow/a.py", "batch"): "#9"}
            self.assertEqual(
                cc.scan(d, known=known),
                [
                    "plugins/night-flow/bin/nightflow/c.py:1: avoid-word: batch (the glossary says Night)"
                ],
            )

    def test_a_known_hit_that_no_longer_hits_is_reported_so_the_list_shrinks(self):
        with tempfile.TemporaryDirectory() as d:
            tree(d, {"bin/nightflow/a.py": "x = 1\n"})
            known = {("plugins/night-flow/bin/nightflow/a.py", "batch"): "#9"}
            self.assertEqual(
                cc.scan(d, known=known),
                [
                    "plugins/night-flow/bin/nightflow/a.py: known-hit: batch no longer hits; remove it (#9)"
                ],
            )


if __name__ == "__main__":
    unittest.main()
