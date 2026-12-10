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


if __name__ == "__main__":
    unittest.main()
