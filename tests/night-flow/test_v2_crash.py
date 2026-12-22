"""An error nobody planned for in the new code ends the night like a stop: an event, the report,
the terminal given back and the traceback kept in the night's folder; `--resume` goes on."""

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_night import world_of
from fake_outside import FakeOutside, night_v2, ticket_prs
from nf import frame, screen
from test_v2_config import run
from test_v2_resume import agent, cut_and_resume, cut_when, start

SAID = "The night stopped: an error night-flow didn't plan for: Boom ("


class Boom(Exception):
    """A bug in night-flow's own code."""

    def __str__(self):
        return "boom"


def events(folder):
    return [json.loads(x) for x in (folder / "events.jsonl").read_text().splitlines()]


class ACrashMidTicket(unittest.TestCase):
    def crashed(self):
        """A night whose own code raises Boom as ticket 1's code agent starts, and its folder."""
        _, top, world = world_of(self, (1, 2))
        fake, home = FakeOutside(world), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        cut = cut_when(fake, agent("ticket", 1), cut=Boom)
        code, lines = start(self, top, home, cut, fake.clock)
        (folder,) = (home / ".night-flow").glob("*/v2-*")
        return code, lines, folder

    def test_it_ends_the_night_with_an_event_the_report_and_the_traceback_kept(self):
        code, lines, folder = self.crashed()
        self.assertEqual(code, 1)
        last = events(folder)[-1]
        self.assertEqual((last["ticket"], last["event"]), ("night", "stopped"))
        self.assertIn("Boom", last["words"])
        self.assertNotIn("boom", last["words"])  # it may hold a path, and a report goes on GitHub
        self.assertIn("Boom: boom", "\n".join(lines))
        self.assertIn("traceback.txt", last["words"])
        self.assertNotIn(str(folder), last["words"])
        report = (folder / "report.md").read_text()
        self.assertIn(SAID, report)
        self.assertIn("No: the night stopped", report)
        kept = (folder / "traceback.txt").read_text()
        self.assertIn("Traceback (most recent call last)", kept)
        self.assertIn("in build\n", kept)  # the line of code it came from
        self.assertIn(f"traceback: {folder / 'traceback.txt'}", lines)
        self.assertEqual(lines[-1], f"report: {folder / 'report.md'}")

    def test_resume_continues_it_and_the_report_drops_the_crash(self):
        night = cut_and_resume(self, agent("ticket", 2), cut=Boom)
        self.assertEqual((night.cut, night.code), (1, 0), night.report)
        self.assertEqual(len(ticket_prs(night.world)), 3)
        self.assertNotIn(1, [a.ticket for a in night.resumed])
        self.assertNotIn("Boom", night.report)
        self.assertIn("Yes", night.report)

    def test_a_crash_in_the_nights_end_resumes_too(self):
        night = cut_and_resume(self, agent("review", "2026-12-21"), cut=Boom)
        self.assertEqual((night.cut, night.code), (1, 0), night.report)
        self.assertEqual([a.kind for a in night.resumed], ["night-review"])

    def test_one_that_comes_back_ends_each_resume_at_once_and_keeps_every_traceback(self):
        _, top, world = world_of(self, (1,))
        fake, home = FakeOutside(world), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        tries = []

        def always(cmd, **how):
            if agent("ticket", 1)(cmd):
                tries.append(cmd)
                raise Boom
            return fake(cmd, **how)

        for k in range(3):
            code, _ = start(self, top, home, always, fake.clock, resume=k > 0)
            self.assertEqual((code, len(tries)), (1, k + 1))
        (folder,) = (home / ".night-flow").glob("*/v2-*")
        kept = (folder / "traceback.txt").read_text()
        self.assertEqual(kept.count("Boom: boom\n"), 3)


class ACrashElsewhere(unittest.TestCase):
    def test_review_again_says_it_and_a_later_review_can_say_yes(self):
        night = night_v2(self)
        night.gate.run = cut_when(night.fake, agent("review", "2026-12-21"), cut=Boom)
        code, _, _ = run(night.gate, night.home, "review", "--v2")
        report = (night.folder / "report.md").read_text()
        self.assertEqual(code, 1)
        self.assertIn("No: the night review stopped: an error night-flow didn't plan for", report)
        self.assertTrue((night.folder / "traceback.txt").exists())
        code, _, _ = run(night.gate, night.home, "review", "--v2")
        self.assertEqual(code, 0)
        self.assertNotIn("Boom", (night.folder / "report.md").read_text())

    def test_the_terminal_is_given_back_when_drawing_is_what_fails(self):
        term = io.StringIO()
        shown = screen.Screen(term, size=lambda: (100, 30), every=None)
        broken = mock.patch.object(frame, "summary", side_effect=Boom)
        with broken, self.assertRaises(Boom), shown:
            shown.see({"ticket": "night", "event": "opened", "at": "2026-12-21T22:00:00Z"})
        self.assertTrue(term.getvalue().endswith(screen.BACK))


if __name__ == "__main__":
    unittest.main()
