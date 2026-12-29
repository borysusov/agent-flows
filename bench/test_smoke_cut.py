"""Tests for `bench/smoke.py cut`, with a real process that stands for the night and a fake `gh`.
Run: python3 -m unittest discover -s bench"""

import contextlib
import io
import json
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup  # noqa: E402
import smoke  # noqa: E402
import smoke_cut  # noqa: E402

REPO = "me/nf-smoke"
# a night: it logs its events, then waits in CI until Ctrl+C, which it logs as night-flow does
NIGHT = """#!{python}
import json, sys, time
from pathlib import Path
assert sys.argv[1:] == ["start"]
folder = Path({state!r}) / "me-nf-smoke" / "v2-2026-12-06"
folder.mkdir(parents=True)
def log(ticket, event, **facts):
    event = dict(at="2026-12-06T00:00:00Z", ticket=ticket, event=event, **facts)
    with open(folder / "events.jsonl", "a") as f:
        f.write(json.dumps(event) + "\\n")
try:
    log("night", "opened", branch="night/2026-12-06")
    log(2, "PR opened", pr="6")
    log(3, "started")
    {then}
    time.sleep(30)
except KeyboardInterrupt:
    log("night", "stopped", words="Ctrl+C")
"""


class Cut(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp, self.sent = Path(tmp.name), []
        self.state, self.night = self.tmp / "state", self.tmp / "night-flow"
        (self.tmp / "bench" / "nf-smoke").mkdir(parents=True)

    def cut(self, then='log(3, "PR opened", pr="7")'):
        self.night.write_text(NIGHT.format(python=sys.executable, state=str(self.state), then=then))
        self.night.chmod(0o755)

        def run(*cmd, input=None, **_):
            self.sent.append((cmd, json.loads(input)))
            return ""

        with (
            mock.patch.object(setup, "STATE", self.state),
            mock.patch.object(setup, "CLONES", self.tmp / "bench"),
            mock.patch.object(setup, "run", run),
            mock.patch.object(smoke, "NIGHT_FLOW", self.night),
            mock.patch.object(smoke_cut, "LOOK", 0.05),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            smoke.main(["cut", REPO])
        return out.getvalue()

    def events(self):
        path = self.state / "me-nf-smoke" / "v2-2026-12-06" / "events.jsonl"
        return [(e["ticket"], e["event"]) for e in map(json.loads, path.read_text().splitlines())]

    def test_stops_the_night_once_the_tickets_pr_is_open(self):
        self.assertIn("cut the night off while #3 was in CI", self.cut())
        self.assertEqual(self.events()[-2:], [(3, "PR opened"), ("night", "stopped")])

    def test_stops_the_night_even_when_this_command_ignores_ctrl_c(self):
        # a shell without job control starts `... &` that way, and the night would inherit it
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.SIG_IGN))
        self.cut()
        self.assertEqual(self.events()[-1], ("night", "stopped"))

    def test_then_the_night_branch_alone_wants_every_thread_resolved(self):
        self.cut()
        [(cmd, ruleset)] = self.sent
        self.assertEqual(cmd[:5], ("gh", "api", f"repos/{REPO}/rulesets", "-X", "POST"))
        self.assertEqual(ruleset["enforcement"], "active")
        self.assertEqual(
            ruleset["conditions"]["ref_name"]["include"], ["refs/heads/night/2026-12-06"]
        )
        [rule] = ruleset["rules"]
        self.assertTrue(rule["parameters"]["required_review_thread_resolution"])
        self.assertEqual(rule["parameters"]["required_approving_review_count"], 0)

    def test_run_again_after_a_cut_it_only_adds_the_ruleset(self):
        self.cut()
        before = self.events()
        self.cut()
        self.assertEqual(self.events(), before)
        self.assertEqual(len(self.sent), 2)

    def test_a_night_that_ended_before_the_ticket_is_no_cut(self):
        with self.assertRaises(SystemExit) as e:
            self.cut(then='log("night", "ended"); sys.exit()')
        self.assertIn("wasn't cut off", str(e.exception.code))
        self.assertEqual(self.sent, [])

    def test_without_a_clone_nothing_starts(self):
        (self.tmp / "bench" / "nf-smoke").rmdir()
        with self.assertRaises(SystemExit) as e:
            self.cut()
        self.assertIn("no clone", str(e.exception.code))
        self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()
