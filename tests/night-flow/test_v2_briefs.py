"""The new code's briefs list only the handoff files written for their run (#459): an agent's
first read never fails on a file that isn't there."""

import unittest

from fake_outside import night_v2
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


if __name__ == "__main__":
    unittest.main()
