"""PRINCIPLES.md: night-flow changes branches only through PRs. It never pushes to the night
branch or the default branch, which a repo may protect with required checks and no bypass."""

import ast
import unittest
from pathlib import Path
from unittest import mock

from fakes import PLUGIN, fix_night, nf

# every `git push` in night-flow's code, as its source reads: the night branch and its start
# tag created as the night opens (only when no earlier start made it), a ticket branch's push
# (a ticket's, the night fix's, a CI fix's: each into the night branch through its PR), and a
# merged branch deleted on GitHub
ALLOWED = {
    """process.run(
                "git",
                "push",
                "--no-verify",  # no owner's hook (#464)
                "--atomic",
                "origin",
                f"{sha}:refs/tags/{night_start_tag(date)}",
                f"{sha}:refs/heads/{base}",
            )""",
    """process.run(
                "git",
                "push",
                "--no-verify",
                "--force-with-lease",
                "origin",
                branch,
                cwd=ticket.worktree,
            )""",
    'process.try_run("git", "push", "--no-verify", "origin", "--delete", branch)',
}


def pushes():
    """The source of each call in night-flow's code whose arguments are "git" then "push"."""
    found = []
    for path in sorted((PLUGIN / "bin" / "nightflow").rglob("*.py")):
        text = path.read_text()
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call):
                continue
            words = [a.value for a in node.args if isinstance(a, ast.Constant)]
            if words[:2] == ["git", "push"]:
                found.append((path.name, ast.get_source_segment(text, node)))
    return found


class NoDirectPush(unittest.TestCase):
    def test_every_git_push_is_a_ticket_branch_s_or_a_branch_deleted(self):
        for name, call in pushes():
            self.assertIn(call, ALLOWED, f"{name}: a push night-flow may not make")

    def test_the_ticket_branch_push_refuses_the_night_and_default_branches(self):
        n = fix_night()
        for branch in ("night/2026-12-06", "main", "night/x"):
            ticket = nf.Ticket(1, Path("."), branch, None)
            with mock.patch.object(nf.process, "run") as run, self.assertRaises(RuntimeError):
                n.ticket_branch.push(ticket)
            run.assert_not_called()

    def test_the_principle_says_so(self):
        text = (PLUGIN / "PRINCIPLES.md").read_text()
        self.assertIn("night-flow changes branches only through PRs", text)


LONG = "https://github.com/" + "o" * 200 + "/app.git"  # past the 300 a message keeps (#449)
RULE = (
    "remote: error: GH013: Repository rule violations found for refs/heads/ticket/1-x.\n"
    "remote: - Cannot force-push to this branch\n"
    f"To {LONG}\n"
    " ! [remote rejected] HEAD -> ticket/1-x (push declined due to repository rule violations)\n"
    f"error: failed to push some refs to '{LONG}'"
)
STALE = (
    "To https://github.com/o/app.git\n ! [rejected]        HEAD -> ticket/1-x (stale info)\n"
    "error: failed to push some refs to 'https://github.com/o/app.git'"
)
SERVER = (
    "To https://github.com/o/app.git\n"
    " ! [remote rejected] HEAD -> ticket/1-x (Internal Server Error)\n"
    "error: failed to push some refs to 'https://github.com/o/app.git'"
)


class RejectedPush(unittest.TestCase):
    """#487: a push GitHub rejects stops only its ticket, for the reason git gives."""

    def push(self, stderr):
        n = fix_night()
        ticket = nf.Ticket(1, Path("."), "ticket/1-x", None)
        error = nf.process.failed(("git", "push", "origin", "HEAD:refs/heads/ticket/1-x"), stderr)
        with mock.patch.object(nf.process, "run", mock.Mock(side_effect=error)):
            n.ticket_branch.push(ticket)

    def test_a_ruleset_s_rejection_stops_the_ticket_with_github_s_words(self):
        with self.assertRaises(nf.TicketStop) as e:
            self.push(RULE)
        reason = nf.reason_of(e.exception)
        self.assertEqual(reason.kind, "push-rejected")
        # GitHub's words and git's, wherever git prints them and however long its output
        self.assertIn("GH013: Repository rule violations found", reason)
        self.assertIn("Cannot force-push to this branch", reason)
        self.assertIn("(push declined due to repository rule violations)", reason)
        self.assertNotIn("To https://", reason)

    def test_a_lease_that_no_longer_holds_is_a_branch_someone_else_pushed(self):
        with self.assertRaises(nf.TicketStop) as e:
            self.push(STALE)
        reason = nf.reason_of(e.exception)
        self.assertEqual(reason.kind, "changed-by-person")
        self.assertIn("moved on GitHub", reason)

    def test_github_failing_on_its_side_is_a_network_error(self):
        with self.assertRaises(nf.NetworkError):
            self.push(SERVER)

    def test_any_other_failure_is_no_ticket_stop(self):
        with self.assertRaises(RuntimeError) as e:
            self.push("fatal: not a git repository")
        self.assertNotIsInstance(e.exception, (nf.TicketStop, nf.NetworkError))


if __name__ == "__main__":
    unittest.main()
