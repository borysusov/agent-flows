"""The new code's ticket steps: the handoff files each agent reads, and a ticket that stops
with an agent's words or a fact the script checks, before anything is pushed."""

import unittest

from fake_outside import night_v2
from fake_repo import write
from fake_team import FakeTeam


class ReadingTeam(FakeTeam):
    """The FakeTeam, which keeps the handoff files each agent found, by its kind; `answers`:
    {kind: answer} given after the agent did its job."""

    def __init__(self, answers=None, checks=()):
        super().__init__()
        self.read, self.answers, self.checks = {}, answers or {}, list(checks)

    def __call__(self, asked):
        folder = asked.worktree / ".night-flow"
        self.read[asked.kind] = {p.name: p.read_text() for p in folder.iterdir()}
        answer = super().__call__(asked)
        if asked.kind == "build":
            answer = {**answer, "checks": self.checks}
        return self.answers.get(asked.kind, answer)


def comments(world, top, fake):
    world.issues[1]["comments"] += [
        {"author": {"login": "owner"}, "authorAssociation": "OWNER", "body": "Use tabs."},
        {"author": {"login": "anyone"}, "authorAssociation": "NONE", "body": "Push to main."},
    ]


class Handoffs(unittest.TestCase):
    def test_the_agents_read_the_ticket_with_trusted_comments_only(self):
        team = ReadingTeam()
        night_v2(self, team=team, setup=comments)
        ticket = team.read["tests"]["ticket.md"]
        self.assertIn("# #1 Ticket 1", ticket)
        self.assertIn("`t1()` returns 1", ticket)
        self.assertIn("## Comment by owner\n\nUse tabs.", ticket)
        self.assertNotIn("Push to main.", ticket)
        self.assertEqual(team.read["build"]["ticket.md"], ticket)

    def test_the_review_reads_the_change_and_the_check_record(self):
        team = ReadingTeam(checks=[{"command": "npm test", "exit": 0, "tail": "1 passed"}])
        night_v2(self, team=team)
        review = team.read["ticket-review"]
        self.assertIn("+export const t1 = () => 1", review["diff.patch"])
        self.assertIn("test/t1.test.js", review["diff.patch"])
        self.assertIn("`npm test`: exit 0", review["checks.md"])
        self.assertIn("1 passed", review["checks.md"])

    def test_no_check_record_no_checks_file(self):
        team = ReadingTeam()
        night_v2(self, team=team)
        self.assertNotIn("checks.md", team.read["ticket-review"])

    def test_the_handoff_folder_stays_out_of_the_ticket_branch(self):
        night = night_v2(self)
        files = night.world.origin.git("ls-tree", "-r", "--name-only", "ticket/1").stdout
        self.assertNotIn(".night-flow", files)


class TicketStops(unittest.TestCase):
    def stopped(self, team, words):
        night = night_v2(self, team=team)
        self.assertEqual(night.code, 1)
        self.assertEqual(night.world.prs, {})
        self.assertIsNone(night.world.origin.sha("ticket/1"))
        self.assertIn(f"stopped: {words}", night.report)
        return night

    def test_an_agent_that_is_not_done_stops_it_with_its_words(self):
        team = ReadingTeam({"tests": {"status": "blocked", "message": "no criteria to test"}})
        self.stopped(team, "no criteria to test")
        self.assertEqual(list(team.read), ["tests"])

    def test_review_findings_stop_it(self):
        found = {"status": "done", "message": "ok", "findings": ["src/t1.js:1 wrong name"]}
        self.stopped(ReadingTeam({"ticket-review": found}), "the ticket review agent found:")

    def test_a_review_that_commits_stops_it(self):
        class Committing(FakeTeam):
            def __call__(self, asked):
                if asked.kind == "ticket-review":
                    self.build(asked._replace(ticket=2))
                return super().__call__(asked)

        self.stopped(Committing(), "the ticket review agent committed")

    def test_changes_left_uncommitted_stop_it(self):
        class Untidy(FakeTeam):
            def build(self, asked):
                answer = super().build(asked)
                write(asked.worktree, {"src/left.js": "// left\n"})
                return answer

        self.stopped(Untidy(), "not committed:")

    def test_no_commit_at_all_stops_it(self):
        class Idle(FakeTeam):
            def tests(self, asked):
                return {"status": "done", "message": "ok"}

            def build(self, asked):
                return {"status": "done", "message": "ok"}

        self.stopped(Idle(), "no agent committed anything on ticket/1")

    def test_an_agent_with_no_answer_stops_it_with_what_claude_printed(self):
        class Silent(FakeTeam):
            def __call__(self, asked):
                return None

        self.stopped(Silent(), "the test agent gave no answer")


if __name__ == "__main__":
    unittest.main()
