"""The skills are the prompts the night's agents and the morning run on: each names only the
handoff files, statuses and answer fields its step has, and keeps the rules a night relies on."""

import re
import unittest

from fakes import PLUGIN
from nf import agent
from nf.steps import STEPS

SKILLS = PLUGIN / "skills"
# what an answer can never be or have, though agents of night-flow before 0.13.0 gave it, and
# the parts of GIVES another step's answer has
STATUSES = set(agent.ANSWER["properties"]["status"]["enum"])
GONE = ("test-wrong", "test-right", "no-tests", "decisions", "seams", "redFlags", "covered")
GONE = (*GONE, "danger", "followUps", "confirmed")


def skill(name):
    return (SKILLS / name / "SKILL.md").read_text()


class EachSkillAndItsStep(unittest.TestCase):
    def test_every_step_has_its_skill_and_every_agents_skill_a_step(self):
        owners = {"prep", "morning"}  # the skills the owner runs
        self.assertEqual(
            {s.skill for s in STEPS.values()} | owners, {p.name for p in SKILLS.iterdir()}
        )

    def test_it_names_only_the_handoff_files_its_agent_may_read(self):
        for step in STEPS.values():
            named = set(re.findall(r"\b[\w-]+\.(?:md|log|patch)\b", skill(step.skill)))
            handoff = {f for s in STEPS.values() for f in s.reads} | {"pr.md"}
            docs = {"AGENTS.md", "CLAUDE.md", "SKILL.md", "README.md", "CONTEXT.md"}
            self.assertLessEqual(named, handoff | docs, step.skill)
            mine = {*step.reads, *(["pr.md"] if step.skill in ("ticket", "review-fix") else [])}
            self.assertLessEqual(named & handoff, mine, step.skill)

    def test_it_asks_only_for_the_answer_its_step_takes(self):
        for step in STEPS.values():
            text = skill(step.skill)
            for name in {*GONE, *agent.GIVES} - {step.gives}:
                self.assertNotIn(f"`{name}`", text, step.skill)
            if step.gives:
                self.assertIn(f"`{step.gives}`", text, step.skill)
            for status in re.findall(r"(?:status|return|answer|stop with) `([\w-]+)`", text, re.I):
                self.assertIn(status, STATUSES | {"question"}, step.skill)
            self.assertNotIn("older night", text, step.skill)

    def test_a_file_that_isnt_there_is_not_for_the_run(self):
        for step in STEPS.values():
            self.assertIn("a file that isn't there is not for this run", skill(step.skill))


class FastChecksOnly(unittest.TestCase):
    """#289: CI is the judge, so no agent is asked to run e2e or the full suite."""

    FULL = re.compile(r"full (test )?suite|run the suite|run (the )?e2e", re.I)

    def test_no_agent_is_asked_to_run_e2e_or_the_full_suite(self):
        for path in SKILLS.glob("*/SKILL.md"):
            for sentence in re.split(r"(?<=[.;:])\s+", path.read_text()):
                if self.FULL.search(sentence):
                    self.assertIn("CI run", sentence, path.parent.name)  # only CI runs them

    def test_the_fix_and_rebase_agents_run_the_fast_ones(self):
        for name in ("ci-fix", "rebase", "fix"):
            self.assertIn("run the fast checks", skill(name), name)


class Tests(unittest.TestCase):
    def setUp(self):
        self.text = skill("tests")

    def test_it_extends_an_existing_test(self):
        self.assertIn("extend that test", self.text)

    def test_it_runs_its_new_tests_once_and_fixes_or_blocks_a_bad_one(self):  # #451
        for words in (
            "Run your new fast tests once",
            "fails on a failed assertion, or because the code the ticket asks for doesn't exist",
            "under 30 seconds",
            "a `timeout` of 120000 (2 minutes)",
            "a test that hits the limit is too slow",
            "fix it and run it again",
            "answer `blocked`, naming the test and why",
        ):
            self.assertIn(words, self.text)

    def test_it_runs_no_end_to_end_test(self):
        step = next(x for x in self.text.splitlines() if x.startswith("3. "))
        for words in ("Don't run an end-to-end test", "`Allowed check:` line"):
            self.assertIn(words, step)
        self.assertIn("never a reason for `blocked`", step)

    def test_nothing_to_test_is_done_with_no_commit(self):  # #514
        self.assertIn("`done`, with nothing committed", self.text)

    def test_tests_are_written_at_the_fastest_level_agents_run(self):  # #359
        self.assertIn("fastest level", self.text)
        self.assertIn("end-to-end only when nothing else covers that interface", self.text)


class Ticket(unittest.TestCase):
    def setUp(self):
        self.text = skill("ticket")

    def test_a_removal_updates_what_names_it_and_tests_that_it_is_gone(self):  # #261
        self.assertIn("A change that removes something", self.text)
        self.assertIn("a test that it's gone", self.text)

    def test_an_unreproduced_bug_is_traced_in_the_code(self):
        self.assertIn("A bug that won't reproduce", self.text)
        self.assertIn("read the code paths that can fail", self.text)

    def test_it_makes_the_tests_pass_with_pocock_s_tdd_or_its_short_fallback(self):  # #374
        for words in ("`mattpocock-skills:tdd`", "if your skills list has it", "red → green"):
            self.assertIn(words, self.text)

    def test_the_acceptance_tests_are_the_agreed_seams_so_it_asks_nobody(self):
        self.assertIn("the acceptance tests are the agreed seams", self.text)
        self.assertIn("the loop runs over them one at a time", self.text)

    def test_a_test_changes_only_under_the_review_gate(self):  # ADR 0003
        self.assertIn("in a commit of its own whose message says why", self.text)
        self.assertIn("A test that contradicts the ticket is one you fix this way", self.text)

    def test_it_gives_the_check_record_and_the_pr_text(self):  # #424
        self.assertIn("Give `checks` on every answer", self.text)
        self.assertIn("`{command, exit, tail}`", self.text)
        self.assertIn("the repo's own PR rules shape it", self.text)

    def test_its_notes_say_what_is_partial_and_decided_and_name_no_handoff_file(self):
        self.assertIn("give a `partial` note", self.text)
        self.assertIn("give a `decision` note", self.text)
        self.assertIn("name no `.night-flow` file", self.text)  # #462


class TicketReview(unittest.TestCase):
    SMELLS = (
        "Mysterious Name",
        "Duplicated Code",
        "Feature Envy",
        "Data Clumps",
        "Primitive Obsession",
        "Repeated Switches",
        "Shotgun Surgery",
        "Divergent Change",
        "Speculative Generality",
        "Message Chains",
        "Middle Man",
        "Refused Bequest",
    )

    def setUp(self):
        self.text = skill("ticket-review")

    def test_it_reads_the_check_record_and_leaves_heavy_checks_to_ci(self):  # #424
        self.assertIn("`.night-flow/checks.md`", self.text)
        self.assertIn(
            "Leave heavy checks (e2e, the full suite, a long script) to the CI", self.text
        )

    def test_it_leaves_an_empty_diff_to_the_script(self):  # #322
        self.assertIn("an empty diff never reaches you", self.text)

    def test_its_standards_axis_carries_code_review_s_smell_list_with_credit(self):  # #374
        for smell in self.SMELLS:
            self.assertIn(f"**{smell}**", self.text)
        self.assertIn("Matt Pocock's `code-review` skill", self.text)
        self.assertIn("documented rules win", self.text)

    def test_a_smell_alone_goes_in_the_message_not_the_findings(self):
        self.assertIn("never a finding on its own", self.text)
        self.assertIn("a possible smell goes in `message`", self.text)

    def test_nobody_answers_it_and_it_writes_no_pr_text(self):
        text = self.text.lower()
        for words in ("ask the user", "gh issue", "subagent", "sub-agent", "setup-matt"):
            self.assertNotIn(words, text)
        for words in ("pr.md", "pull_request_template", "pr body", "pr rules"):
            self.assertNotIn(words, text)

    def test_it_checks_the_change_against_prep_s_notes_for_the_ticket(self):  # #515
        for words in (
            "Check the change against prep's notes for the ticket",
            "the ticket's text and trusted comments in `.night-flow/ticket.md`",
            "`## Comment by <login>`",
            "`## night-flow ticket notes`",
            "only a decision a note leaves to the owner is a line",
            "A finding a note applies to names that note",
        ):
            self.assertIn(words, self.text)

    def test_a_change_across_an_owner_line_in_the_notes_stops_as_a_question(self):  # #515
        for words in (
            '"don\'t change", "owner\'s call" or "stop and ask"',
            "quoting the note it crosses",
            "in about 3 short lines (the note, the numbers, the options)",
            "return `question` as step 5 says if the fix crossed a line of prep's notes",
        ):
            self.assertIn(words, self.text)

    def test_a_changed_or_bad_test_is_judged_and_the_fix_agent_changes_it(self):  # #451
        last = next(x for x in self.text.splitlines() if x.startswith("Return `blocked`"))
        for words in ("too slow", "wrong level", "naming the test and the problem", "a finding"):
            self.assertIn(words, last)
        self.assertIn("Refuse it as a finding when it weakens the check", self.text)

    def test_it_finds_the_changed_tests_and_check_settings_in_the_diff_itself(self):  # #588
        for words in (
            "Go through every file in the diff",
            "each test from before this ticket",
            "whatever the tool and whatever file holds it",
            "judge each change to a test or a check setting as step 3 says",
            "step 3 for each test and check setting they touch",
        ):
            self.assertIn(words, self.text)


class TheOthers(unittest.TestCase):
    def test_a_later_fix_agent_reads_the_reviews_findings_for_context(self):
        for name in ("ci-fix", "rebase"):
            self.assertIn("`.night-flow/review-findings.md` holds", skill(name), name)

    def test_the_rebase_keeps_both_sides(self):
        self.assertIn("keeping the intent of both sides", skill("rebase"))
        self.assertIn("--abort", skill("rebase"))

    def test_a_second_review_decides_after_a_review_fix(self):
        self.assertIn("a second review decides", skill("review-fix"))

    def test_a_check_that_failed_before_tonight_is_no_finding(self):
        for name in ("ticket-review", "review"):
            self.assertIn("unless it already failed before tonight", skill(name), name)

    def test_the_night_review_reads_the_file_list_then_one_files_diff_at_a_time(self):  # #460
        self.assertIn("git diff --stat night-start-$ARGUMENTS..HEAD", skill("review"))
        self.assertIn("never the whole diff in one read", skill("review"))

    def test_the_morning_offers_follow_ups_and_marks_the_nights_pr_ready(self):  # #440
        for words in (
            "`## Follow-ups`",
            "offer to file it",
            "Create the first, show its link, then the rest",
            "conflict",
            "`gh pr ready <url>`",
            "Never merge it",
            "Write `morning.md` in the night folder",
        ):
            self.assertIn(words, skill("morning"))

    def test_the_morning_links_only_pages_there_are(self):
        for path in (SKILLS / "morning").glob("*.md"):
            for link in re.findall(r"\]\(([\w-]+\.md)\)", path.read_text()):
                self.assertTrue(path.with_name(link).is_file(), f"{path.name}: {link}")


if __name__ == "__main__":
    unittest.main()
