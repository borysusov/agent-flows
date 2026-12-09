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

    def test_a_word_is_found_in_any_case_inside_identifiers_and_text(self):
        text = (
            "x = 1\nclass AgentRunner:\nself.runner = RunnerOf()\n"
            "# the Runners stop\nRUNNER_CAP = 2\nshipper_of = 1\n"
        )
        self.assertEqual(
            cc.avoid_hits(text, ["Runner", "Shipper"]),
            [(2, "Runner"), (3, "Runner"), (4, "Runner"), (5, "Runner"), (6, "Shipper")],
        )

    def test_a_word_is_found_in_its_inflected_forms(self):
        text = "validated\nvalidation\nvalidating\nstaged\nstaging\ncategories\nbatches\n"
        hits = cc.avoid_hits(text, ["validate", "stage", "category", "batch"])
        self.assertEqual([line for line, _ in hits], [1, 2, 3, 4, 5, 6, 7])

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
        text = (
            "from .agents import x\nfrom . import (\n    core,\n    errors,\n)\n"
            "import nightflow.shipping\n"
        )
        self.assertEqual(
            cc.removed_hits(text, python=True), [(1, "agents"), (2, "errors"), (6, "shipping")]
        )

    def test_imports_from_other_packages_are_not_night_flow_modules(self):
        text = "from email import errors\nimport agents\nfrom os.errors import x\n"
        self.assertEqual(cc.removed_hits(text, python=True), [])

    def test_a_module_path_in_any_text_is_found(self):
        text = (
            'patch("nightflow.night_agents.go")\nsee `nightflow/errors.py`\nand shipping.py\n'
            "# was from .agents import x\n"
        )
        self.assertEqual(
            cc.removed_hits(text, python=False),
            [(1, "night_agents"), (2, "errors"), (3, "shipping"), (4, "agents")],
        )

    def test_a_python_import_in_markdown_code_is_found(self):
        text = "```\nfrom nightflow import core, shipping\nimport nightflow.errors\n```\n"
        self.assertEqual(cc.removed_hits(text, python=False), [(2, "shipping"), (3, "errors")])

    def test_a_plain_english_name_is_found_only_as_a_module(self):
        # the trade-off: prose like "the shipping module" is not found either
        text = (
            "agents start no servers\nerrors, then shipping\nresults.errors\nthe shipping module\n"
        )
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
        self.assertEqual(cc.constant_hits(sources), [("b.py", 2, "LIMIT", "a.py", 2)])

    def test_a_constant_set_twice_in_one_module_is_found(self):
        sources = {"a.py": "LIMIT = 30\nif x:\n    LIMIT = 5\nLIMIT: int = 40\n"}
        self.assertEqual(cc.constant_hits(sources), [("a.py", 4, "LIMIT", "a.py", 1)])

    def test_lower_case_and_local_names_are_not_constants(self):
        sources = {
            "a.py": "limit = 1\ndef f():\n    LIMIT = 2\n",
            "b.py": "limit = 1\nLIMIT_2 = 3\n",
        }
        self.assertEqual(cc.constant_hits(sources), [])

    def test_each_step_module_declares_the_step_contract(self):
        sources = {
            "steps/build.py": "STEP = Step('build')\nSCHEMA = {}\n",
            "steps/rebase.py": "STEP = Step('rebase')\nSCHEMA = {}\n",
        }
        self.assertEqual(cc.constant_hits(sources), [])

    def test_a_loop_or_an_update_is_no_definition(self):
        sources = {"a.py": "X = 1\nX += 1\nfor X in y:\n    pass\n"}
        self.assertEqual(cc.constant_hits(sources), [])

    def test_a_tuple_assignment_defines_each_name(self):
        sources = {"a.py": "A, B = 1, 2\n", "b.py": "B = 3\n"}
        self.assertEqual(cc.constant_hits(sources), [("b.py", 1, "B", "a.py", 1)])


def tree(root, files, tests=None):
    """Write `files` ({path under plugins/night-flow: text}) under `root`, with the glossary,
    and `tests` ({path under tests/night-flow: text})."""
    for folder, named in (
        ("plugins/night-flow", {"GLOSSARY.md": GLOSSARY, **files}),
        ("tests/night-flow", tests or {}),
    ):
        for name, text in named.items():
            path = Path(root, folder, name)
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
                    "README.md": "see nightfiles\n",
                    "CHANGELOG.md": "removed nightfiles\n",
                },
                tests={
                    "test_a.py": "from nightflow import agents\n",
                    "test_b.py": "batch = 1  # tests may say any word\n",
                },
            )
            self.assertEqual(
                cc.scan(d, known={}),
                [
                    "plugins/night-flow/README.md:1: removed-module: nightfiles",
                    "plugins/night-flow/bin/nightflow/a.py:1: avoid-word: batch "
                    "(the glossary says Night)",
                    "plugins/night-flow/bin/nightflow/steps/b.py:1: constant-twice: LIMIT also at"
                    " plugins/night-flow/bin/nightflow/a.py:2",
                    "plugins/night-flow/skills/prep/SKILL.md:1: avoid-word: state folder"
                    " (the glossary says Night folder)",
                    "tests/night-flow/test_a.py:1: removed-module: agents",
                ],
            )

    def test_known_hits_are_left_out_while_their_count_holds(self):
        with tempfile.TemporaryDirectory() as d:
            tree(
                d,
                {
                    "bin/nightflow/a.py": "x = Batch()\ny = 1  # one batch\n",
                    "bin/nightflow/c.py": "batch\n",
                },
            )
            known = {(f"{NF}/a.py", "batch"): (2, "#9")}
            self.assertEqual(
                cc.scan(d, known=known),
                [f"{NF}/c.py:1: avoid-word: batch (the glossary says Night)"],
            )

    def test_a_new_hit_in_a_known_file_fails_and_shows_every_hit(self):
        with tempfile.TemporaryDirectory() as d:
            tree(d, {"bin/nightflow/a.py": "x = Batch()\ny = 1  # one batch\n"})
            known = {(f"{NF}/a.py", "batch"): (1, "#9")}
            self.assertEqual(
                cc.scan(d, known=known),
                [
                    f"{NF}/a.py:1: avoid-word: batch (the glossary says Night)",
                    f"{NF}/a.py:2: avoid-word: batch (the glossary says Night)",
                    f"{NF}/a.py: known-hit: batch hits 2 times, KNOWN says 1 (#9)",
                ],
            )

    def test_fewer_hits_than_known_fails_so_the_list_shrinks(self):
        with tempfile.TemporaryDirectory() as d:
            tree(d, {"bin/nightflow/a.py": "x = 1  # a batch\n"})
            known = {(f"{NF}/a.py", "batch"): (3, "#9"), (f"{NF}/b.py", "LIMIT"): (1, "#9")}
            self.assertEqual(
                cc.scan(d, known=known),
                [
                    f"{NF}/a.py: known-hit: batch hits 1 times, KNOWN says 3 (#9)",
                    f"{NF}/b.py: known-hit: LIMIT hits 0 times, KNOWN says 1 (#9)",
                ],
            )


NF = "plugins/night-flow/bin/nightflow"


if __name__ == "__main__":
    unittest.main()
