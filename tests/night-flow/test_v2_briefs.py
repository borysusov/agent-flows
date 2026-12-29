"""Briefs list only the handoff files written for their run (#459): an agent's
first read never fails on a file that isn't there."""

import json
import unittest

import fake_faults as ff
from fake_outside import night_v2
from fake_team import DONE
from fakes import FACTS
from nf import agent, events, report
from test_v2_config import run
from test_v2_end import NIGHT, Team, not_ready
from test_v2_queue import Blocks
from test_v2_resume import before_ticket, cut_and_resume
from test_v2_review import FOUND, Reviews

LEAD = "Your handoff files, in `.night-flow/`: "


def listed(prompt):
    """The handoff files a prompt lists, or None when it lists none."""
    for line in prompt.splitlines():
        if line.startswith(LEAD):
            return line[len(LEAD) :].rstrip(".").replace("`", "").split(", ")
    return None


class Listing(Reviews):
    """The Reviews team, which also keeps each run's prompt with the files it found."""

    def __init__(self, *findings):
        super().__init__(*findings)
        self.prompts = []

    def __call__(self, asked):
        self.prompts.append(asked.prompt)
        return super().__call__(asked)


class BriefsListTheirFiles(unittest.TestCase):
    def setUp(self):
        self.team = Listing([FOUND], [])
        self.night = night_v2(self, team=self.team)
        self.runs = list(zip(self.team.read, map(listed, self.team.prompts)))

    def test_every_file_a_brief_lists_is_there(self):
        self.assertEqual(self.night.code, 0)
        for (kind, found), files in self.runs:
            self.assertIsNotNone(files, kind)
            self.assertLessEqual(set(files), set(found), kind)

    def test_each_agent_gets_the_files_of_its_run(self):
        briefs = [(kind, files) for (kind, _), files in self.runs]
        self.assertEqual(
            briefs,
            [
                ("tests", ["ticket.md", "review-gate.md"]),
                ("build", ["ticket.md", "review-gate.md"]),
                ("ticket-review", ["ticket.md", "review-gate.md", "diff.patch", "fact-list.md"]),
                ("review-fix", ["ticket.md", "review-gate.md", "review-findings.md"]),
                (
                    "ticket-review",
                    [
                        "ticket.md",
                        "review-gate.md",
                        "diff.patch",
                        "fact-list.md",
                        "review-findings.md",
                    ],
                ),
                ("night-review", ["tickets.md"]),
            ],
        )


class TheMorningReadsANight(unittest.TestCase):
    """What the morning skill's pages name is what a night writes."""

    def page(self, name):
        return (agent.PLUGIN / "skills" / "morning" / name).read_text()

    def test_its_files_events_and_facts(self):
        def setup(world, top, fake):
            world.red.update(test=1)

        night = night_v2(self, tickets=(1,), team=Reviews([FOUND], []), setup=setup)
        written = [json.loads(x) for x in (night.folder / "events.jsonl").read_text().splitlines()]
        retro, skill = self.page("retro.md"), self.page("SKILL.md")
        rows = {"merged": "pr", "reviewed": "findings", "review fix done": "left"}
        rows.update({"night review agent done": "findings", "CI re-run": "checks"})
        for event, fact in rows.items():
            self.assertRegex(retro, rf"`{event}`[^|]*`{fact}`")
            self.assertTrue([e for e in written if e["event"] == event and fact in e], event)
        self.assertIn("Night branch: `night/", night.report)
        self.assertIn("`Night branch:` line", skill)
        for section in ("## Can you merge?", "## Tickets", "## The night review"):
            self.assertIn(f"`{section}`", skill)
            self.assertIn(section, night.report)

    def test_the_reviews_question_comes_before_can_you_merge(self):
        question = {"ticket": "night", "event": "night review agent question", "words": "Which?"}
        text = report.text([question])
        for said in (text, self.page("SKILL.md")):
            self.assertLess(said.index("## Your decision"), said.index("## Can you merge?"))


class HandWrittenEvents(unittest.TestCase):
    """The events tests write by hand (fakes.ev) have the facts real nights write."""

    def test_each_has_the_facts_of_a_real_nights(self):
        def red(world, top, fake):
            world.red.update(test=1)
            world.fail("pr create", ff.BAD_GATEWAY)  # a wait

        def red_night_pr(world, top, fake):
            world.when(f"pr create --head {NIGHT}", lambda: world.red.update(test=99))

        unfixed = Team(review=[FOUND])
        unfixed.fix = lambda asked: DONE  # the night fix commits nothing
        asks = Team(review={"status": "question", "message": "0 or an error?"})
        nights = [
            night_v2(self, team=Reviews([FOUND], []), setup=red),
            night_v2(self, team=unfixed, setup=red_night_pr),
            night_v2(self, tickets=(1, 2), team=asks, setup=not_ready(2)),
        ]
        early = cut_and_resume(self, before_ticket(3), team=Blocks({2: "no spec", 3: "no spec"}))
        early.fake.team = Team({"status": "blocked", "message": "no diff"})
        run(early.gate, early.home, "review")
        written = {}
        for e in (e for night in [*nights, early] for e in events.read(night.folder)):
            facts = set(e) - {"at", "ticket", "event", "notes"}
            written.setdefault(e["event"], []).append(sorted(facts))
        for event, facts in FACTS.items():
            with self.subTest(event):
                self.assertIn(event, written)
                for real in written[event]:
                    self.assertEqual(real, sorted(facts.split()))


if __name__ == "__main__":
    unittest.main()
