"""PRINCIPLES.md: night-flow changes branches only through PRs. It never pushes to the night
branch or the default branch, which a repo may protect with required checks and no bypass."""

import ast
import re
import unittest

from fake_outside import night_v2
from fakes import PLUGIN
from test_v2_end import FOUND, Team

# every `git push` in night-flow's code, as its source reads: the night branch and its start tag
# created as the night opens, a branch deleted on GitHub, and a branch's push (a ticket's or a
# night fix's: each into the night branch through its PR)
ALLOWED = {
    '["push", "-q", "--atomic", "origin", *refs]',
    '["push", "-q", f"--force-with-lease={ref}:{sha}", "origin", f":{ref}"]',
    '["push", "-q", "--force-with-lease", "origin", f"HEAD:refs/heads/{branch}"]',
}


def pushes():
    """The source of each list in night-flow's code that starts with "push": git's arguments."""
    for path in sorted((PLUGIN / "bin" / "nf").glob("*.py")):
        text = path.read_text()
        for node in ast.walk(ast.parse(text)):
            first = node.elts[:1] if isinstance(node, (ast.List, ast.Tuple)) else []
            if [getattr(x, "value", None) for x in first] == ["push"]:
                yield ast.get_source_segment(text, node)


class NoDirectPush(unittest.TestCase):
    def test_the_code_has_these_pushes_and_no_other(self):
        self.assertEqual(set(pushes()), ALLOWED)

    def test_a_whole_night_creates_its_branch_and_pushes_only_ticket_and_fix_branches(self):
        sent = []

        def setup(world, top, fake):
            class Watched(type(fake)):
                def __call__(self, cmd, *args, **kw):
                    sent.extend([cmd] if cmd[0] == "git" and "push" in cmd else [])
                    return super().__call__(cmd, *args, **kw)

            fake.__class__ = Watched

        night = night_v2(self, tickets=(1, 2), team=Team([FOUND]), setup=setup)
        self.assertEqual(night.code, 0)
        self.assertIn("refs/heads/night/2026-12-21", " ".join(sent[0]))
        self.assertGreater(len(sent), 3)
        for cmd in sent[1:]:
            (ref,) = re.findall(r"^(?:HEAD)?:refs/heads/(\S+)$", "\n".join(cmd), re.M)
            self.assertRegex(ref, r"^(ticket|review-fix)/")

    def test_the_principle_says_so(self):
        text = (PLUGIN / "PRINCIPLES.md").read_text()
        self.assertIn("night-flow changes branches only through PRs", text)


if __name__ == "__main__":
    unittest.main()
