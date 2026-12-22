"""The new code's gateway: a call gives its stdout; a failed one is retried with growing pauses
for about an hour, honouring a reset time the service states, then stops with its own words. A
check stops at once, a write that landed is looked up instead of sent again, and every call has
a time limit."""

import json
import sys
import time
import unittest

import fakes  # noqa: F401  it puts bin/ on the path
from fake_launch import FakeClock
from nf import outside
from nf.outside import Outside, Stop

PY = sys.executable
DOWN = (1, "", "HTTP 502: Bad Gateway")
OK = (0, "hi\n", "")


class Script:
    """An adapter that answers each call from `answers` in turn ((code, stdout, stderr)), then
    OK; `gh api rate_limit` gets `limits` (exit 1 when None). `calls`: (cmd, limit) of each."""

    def __init__(self, *answers, limits=None):
        self.answers, self.limits, self.calls = list(answers), limits, []

    def __call__(self, cmd, cwd=None, input=None, env=None, limit=None):
        self.calls.append((cmd, limit))
        if cmd[:3] == ["gh", "api", "rate_limit"]:
            return (0, json.dumps(self.limits), "") if self.limits else DOWN
        if cmd[1:3] == ["auth", "status"]:
            return 0, json.dumps({"loggedIn": True}), ""
        return self.answers.pop(0) if self.answers else OK

    def sent(self, tool):
        return [
            cmd for cmd, _ in self.calls if cmd[0] == tool and cmd[1:3] != ["api", "rate_limit"]
        ]


def gateway(script):
    clock = FakeClock()
    return Outside(script, now=clock.now, sleep=clock.sleep), clock


class RealCalls(unittest.TestCase):
    def test_a_call_gives_its_stdout(self):
        self.assertEqual(Outside().call(PY, ["-c", "print('hi')"]), "hi\n")

    def test_a_call_reads_its_input(self):
        out = Outside().call(PY, ["-c", "import sys; print(sys.stdin.read())"], input="in")
        self.assertEqual(out, "in\n")

    def test_a_failed_check_stops_with_the_last_lines_it_printed(self):
        script = "import sys; print('\\n'.join(map(str, range(20))), file=sys.stderr); sys.exit(3)"
        with self.assertRaises(Stop) as stop:
            Outside().call(PY, ["-c", script], check=True)
        self.assertEqual(stop.exception.words.splitlines(), [str(i) for i in range(10, 20)])

    def test_a_failed_check_with_no_stderr_stops_with_its_stdout(self):
        with self.assertRaises(Stop) as stop:
            Outside().call(PY, ["-c", "print('refused'); raise SystemExit(1)"], check=True)
        self.assertEqual(stop.exception.words, "refused")

    def test_a_program_that_is_not_there_fails(self):
        code, _, err = outside.run_process(["night-flow-no-such-program"])
        self.assertEqual(code, 127)
        self.assertIn("night-flow-no-such-program", err)

    def test_a_hung_call_is_stopped_at_its_time_limit(self):
        began = time.monotonic()
        code, _, err = outside.run_process([PY, "-c", "import time; time.sleep(30)"], limit=0.5)
        self.assertLess(time.monotonic() - began, 10)
        self.assertNotEqual(code, 0)
        self.assertIn("no answer in 0.5 seconds", err)


class TheOneFailureRule(unittest.TestCase):
    def test_a_failed_call_is_retried_with_growing_pauses_until_it_answers(self):
        script = Script(DOWN, DOWN, DOWN)
        gate, clock = gateway(script)
        self.assertEqual(gate.call("git", ["fetch"]), "hi\n")
        self.assertEqual(clock.slept, [30, 60, 120])

    def test_a_call_that_keeps_failing_stops_with_its_own_words_after_about_an_hour(self):
        script = Script(*[DOWN] * 50)
        gate, clock = gateway(script)
        with self.assertRaises(Stop) as stop:
            gate.call("gh", ["issue", "view", "1"])
        self.assertEqual(stop.exception.words, "HTTP 502: Bad Gateway")
        self.assertEqual(clock.slept[:5], [30, 60, 120, 300, 600])
        self.assertTrue(55 * 60 <= sum(clock.slept) <= 65 * 60, sum(clock.slept))
        self.assertEqual(len(script.sent("gh")), len(clock.slept) + 1)

    def test_a_check_that_fails_stops_at_once(self):
        script = Script((1, "", "CONFLICT (content): Merge conflict in a.js"))
        gate, clock = gateway(script)
        with self.assertRaises(Stop) as stop:
            gate.call("git", ["rebase", "main"], check=True)
        self.assertIn("Merge conflict in a.js", stop.exception.words)
        self.assertEqual((clock.slept, len(script.calls)), ([], 1))

    def test_a_check_can_read_the_failed_output_to_say_it_is_the_answer(self):
        spent = lambda out: "cost" in out  # noqa: E731
        script = Script((1, "no cost", ""), (1, "out of money", ""))
        gate, clock = gateway(script)
        with self.assertRaises(Stop):
            gate.call("git", ["push"], check=spent)
        self.assertEqual(len(script.calls), 1)
        gate.call("git", ["push"], check=spent)  # "out of money": retried, then OK
        self.assertEqual((len(script.calls), clock.slept), (3, [30]))

    def test_gh_with_no_login_stops_at_once(self):
        no_login = (4, "", "To get started with GitHub CLI, please run:  gh auth login")
        gate, clock = gateway(Script(no_login))
        with self.assertRaises(Stop) as stop:
            gate.call("gh", ["issue", "view", "1"])
        self.assertEqual((stop.exception.words, clock.slept), (no_login[2], []))

    def test_a_write_that_landed_is_looked_up_and_not_sent_again(self):
        script = Script(DOWN)
        gate, _ = gateway(script)
        url = gate.call("gh", ["pr", "create"], look=lambda: "https://github.com/o/app/pull/7")
        self.assertEqual(url, "https://github.com/o/app/pull/7")
        self.assertEqual(len(script.sent("gh")), 1)

    def test_a_write_that_did_not_land_is_sent_again(self):
        script = Script(DOWN)
        gate, _ = gateway(script)
        self.assertEqual(gate.call("gh", ["pr", "comment"], look=lambda: None), "hi\n")
        self.assertEqual(len(script.sent("gh")), 2)

    def test_a_usage_limit_waits_for_the_reset_claude_states(self):
        refused = json.dumps({"api_error_params": {"rate_limit_info": {"resetsAt": 3 * 3600}}})
        script = Script((1, refused, ""))
        gate, clock = gateway(script)
        gate.call("claude", ["-p", "x"])
        self.assertEqual(clock.slept, [3 * 3600 + outside.MARGIN])

    def test_a_reset_too_far_off_stops_at_once(self):
        far = json.dumps({"resetsAt": outside.RESET_WAIT + 3600})
        gate, clock = gateway(Script((1, far, "")))
        with self.assertRaises(Stop):
            gate.call("claude", ["-p", "x"])
        self.assertEqual(clock.slept, [])

    def test_a_github_rate_limit_waits_for_the_reset_github_states(self):
        limits = {
            "resources": {"core": {"remaining": 0, "reset": 1800}, "graphql": {"remaining": 9}}
        }
        script = Script((1, "", "HTTP 403: API rate limit exceeded"), limits=limits)
        gate, clock = gateway(script)
        gate.call("gh", ["issue", "view", "1"])
        self.assertEqual(clock.slept, [1800 + outside.MARGIN])

    def test_a_reset_already_past_waits_the_usual_pause(self):
        limits = {"resources": {"core": {"remaining": 0, "reset": -50}}}
        gate, clock = gateway(Script(DOWN, limits=limits))
        gate.call("gh", ["issue", "view", "1"])
        self.assertEqual(clock.slept, [30])

    def test_each_wait_is_told_with_the_calls_words(self):
        gate, _ = gateway(Script(DOWN))
        told = []
        gate.waiting = lambda words, seconds: told.append((words, seconds))
        gate.call("git", ["fetch"])
        self.assertEqual(told, [("HTTP 502: Bad Gateway", 30)])

    def test_a_claude_run_gets_a_long_time_limit_and_gh_and_git_short_ones(self):
        script = Script()
        gate, _ = gateway(script)
        for tool in ("claude", "gh", "git"):
            gate.call(tool, [])
        limits = dict((cmd[0], limit) for cmd, limit in script.calls)
        self.assertEqual(limits["claude"], outside.LIMITS["claude"])
        self.assertEqual(limits["gh"], outside.LIMIT)
        self.assertEqual(limits["git"], outside.LIMIT)
        self.assertGreater(limits["claude"], limits["gh"])


if __name__ == "__main__":
    unittest.main()
