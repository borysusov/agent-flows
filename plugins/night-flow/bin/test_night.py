"""A whole night through its queue: slots, solo tickets, the terminal, stops and limits."""

import contextlib
import datetime
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fakes import (
    BUDGET,
    DONE_OUT,
    FakeGitHub,
    agent_night,
    fix_night,
    issue,
    limited,
    merged_now,
    most_at_once,
    nf,
    patch_all,
    queue_night,
)

HERE = Path(__file__).resolve().parent


def agent_that(code):
    """An agent_cmd stand-in: a Python process running `code`."""
    return lambda *a, **k: [sys.executable, "-c", code]


def agent_printing(*outputs, code=1):
    """A fake claude -p that prints the next of `outputs` (as JSON) on each run."""
    count = Path(tempfile.mkdtemp()) / "count"
    script = (
        "import json, pathlib, sys\n"
        f"p = pathlib.Path({str(count)!r})\n"
        "i = int(p.read_text()) if p.exists() else 0\n"
        "p.write_text(str(i + 1))\n"
        f"outs = {json.dumps([json.dumps(o) for o in outputs])}\n"
        "out = json.loads(outs[min(i, len(outs) - 1)])\n"
        "print(json.dumps(out))\n"
        f"sys.exit(0 if 'structured_output' in out else {code})\n"
    )
    return agent_that(script)


# an API key with no credit left: Claude Code's message for the API's billing error (2.1)
NO_CREDIT = {
    "type": "result",
    "subtype": "success",
    "is_error": True,
    "result": "Credit balance is too low",
    "total_cost_usd": 0,
}


DONE = 'import json; print(json.dumps({"structured_output": {"status": "done", "message": "ok"}}))'


class SoloTicket(unittest.TestCase):
    def test_a_night_with_a_solo_ticket(self):
        """cap 2: the solo ticket runs with nothing beside it, the others two at a time."""
        n = queue_night([1, 2, 3, 4, 5])
        n.cap = 2
        n.queue.candidates = lambda ts: [
            issue(t, f"l{t}", solo=t == 3)
            for t in ts
            if str(t) not in n.results and t not in n.queue.running
        ]
        seen = []  # the tickets running each time one starts

        def build_ticket(i):
            with n.lock:
                seen.append(sorted(n.queue.running))
            time.sleep(0.05)
            n.results[str(i["number"])] = {"status": "merged"}

        n.flow.ticket = build_ticket
        with (
            patch_all("POLL", 0.01),
            patch_all("render_report", lambda state: ""),
        ):
            n.run()
        self.assertEqual(len(seen), 5)
        self.assertIn([3], seen)
        self.assertTrue(all(3 not in s for s in seen if s != [3]))
        self.assertIn(2, {len(s) for s in seen})  # the others still ran two at a time

    def test_a_ticket_that_ends_while_the_queue_is_read_does_not_end_the_night(self):
        """#5 runs; the queue read leaves solo #3 waiting; #5 ends before the loop checks for
        an idle night. #3 must still start."""
        n = queue_night([5, 3])
        n.cap = 2
        n.queue.candidates = lambda ts: [
            issue(t, f"l{t}", solo=t == 3)
            for t in ts
            if str(t) not in n.results and t not in n.queue.running
        ]
        running5 = threading.Event()

        def build_ticket(i):
            running5.set()
            time.sleep(0.05)
            n.results[str(i["number"])] = {"status": "merged"}

        n.flow.ticket = build_ticket
        queue = n.view.queue

        def queue_then_5_ends(waits):
            queue(waits)
            end = time.time() + 2
            while 3 in waits and running5.is_set() and 5 in n.queue.running and time.time() < end:
                time.sleep(0.005)

        n.view.queue = queue_then_5_ends
        with (
            patch_all("POLL", 0.01),
            patch_all("ISSUE_POLL", 0),
            patch_all("render_report", lambda state: ""),
        ):
            n.run()
        self.assertEqual(n.results.get("3"), {"status": "merged", "tmp": "removed"})


class Cap(unittest.TestCase):
    def test_a_fake_night_keeps_to_its_cap(self):
        self.assertEqual(most_at_once(3), 3)
        self.assertEqual(most_at_once(1), 1)


class NotReady(unittest.TestCase):
    def test_the_night_records_why_tickets_wait_and_its_pid(self):
        n = queue_night([1, 2])
        n.record = nf.Night.record.__get__(n)
        candidates = n.queue.candidates
        n.queue.candidates = lambda ts: [
            issue(2, blocked_by=[(9, "OPEN")]) if c["number"] == 2 else c for c in candidates(ts)
        ]
        with (
            patch_all("POLL", 0.05),
            patch_all("render_report", lambda state: ""),
        ):
            n.run()
        self.assertEqual(n.results["_night"]["notReady"], {"2": "blocked by #9"})
        self.assertEqual(n.results["_night"]["pid"], os.getpid())


class MergeBesideSolo(unittest.TestCase):
    def test_a_merge_is_recorded_while_a_solo_ticket_builds(self):
        """#246: #1's PR merges while solo #2 builds: its merge is logged and its issue closed
        then, not once #2 ends, and the report times #1 to its merge."""
        n = queue_night([1, 2])
        n.cap, n.queue.parked, n.base = 3, set(), "night/x"
        n.queue.candidates = lambda ts: [
            issue(t, f"l{t}", solo=t == 2)
            for t in ts
            if str(t) not in n.results and t not in n.queue.running
        ]
        solo_builds, recorded = threading.Event(), threading.Event()
        beside_solo = {}  # what happened while #2 was still on the machine

        def log(msg, *a, **k):
            if msg == "#1 merged":
                beside_solo["logged"] = 2 in n.queue.running
            nf.Night.log(n, msg, *a, **k)
            if msg == "#1 merged":
                recorded.set()

        def close(args):
            beside_solo["closed"] = 2 in n.queue.running
            return ""

        n.github = FakeGitHub({"pr create": "https://pr/1", "issue close": close}, default=[])

        def build_ticket(i):
            if i["number"] == 2:  # the solo ticket builds until #1's merge is recorded (or 3 s)
                solo_builds.set()
                recorded.wait(3)
                n.tickets.merged(2)
                n.log("#2 merged")
                return
            n.tickets.start(1)
            pr, _ = n.flow.ship(
                nf.Ticket(1, Path("."), "ticket/1-x", None), "t", "b", {}, lambda pr: None
            )
            n.flow.close(1, pr, "")

        n.flow.ticket, n.log = build_ticket, log
        n.flow.rebase = mock.Mock(return_value=None)
        n.flow.wait = lambda *a, **k: (solo_builds.wait(3), nf.ci_wait.Merged())[1]
        with (
            patch_all("POLL", 0.01),
            patch_all("run", lambda *c, cwd=None: "abc"),
            patch_all("try_run", mock.Mock()),
            patch_all("render_report", lambda state: ""),
        ):
            n.run()
        self.assertEqual(beside_solo, {"logged": True, "closed": True})
        order = [line.msg for line in nf.read_log(n.state) if line.msg.endswith(" merged")]
        self.assertEqual(order, ["#1 merged", "#2 merged"])
        took = nf.spans(nf.read_log(n.state))
        self.assertLessEqual(took["1"], took["2"])


class QueueReadFails(unittest.TestCase):
    def test_a_failed_queue_read_while_a_ticket_runs_leaves_the_night_going(self):
        n = queue_night([1, 2])
        n.base, n.cap, reads = "night/2026-12-07", 2, []

        def candidates(ts):
            reads.append(ts)
            if len(reads) == 1:
                return [issue(1)]  # #2 isn't ready yet
            if len(reads) == 2:  # while #1 runs
                raise nf.NetworkError("gh issue view 2 failed: connection refused")
            return [issue(t) for t in ts if str(t) not in n.results and t not in n.queue.running]

        n.queue.candidates = candidates
        with (
            patch_all("ISSUE_POLL", 0),
            patch_all("POLL", 0.01),
            patch_all("render_report", lambda state: ""),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(n.run(), 0)
        self.assertEqual(sorted(n.started), [1, 2])  # #2 started on a later read
        self.assertEqual(n.stops, [])


class Waiting(unittest.TestCase):
    def test_a_freed_slot_and_the_review_do_not_wait_for_the_poll(self):
        n = queue_night([1, 2])
        with (
            patch_all("POLL", 5),
            patch_all("render_report", lambda state: ""),
        ):
            t0 = time.time()
            n.run()
            end = time.time()
        # cap 1: #2 starts when #1 frees the slot, not 5 s later
        self.assertLess(n.started[2] - t0, 3)
        self.assertEqual(len(n.reviewed), 1)
        # and the review starts right after #2
        self.assertLess(n.reviewed[0] - t0, 4)
        self.assertLess(end - t0, 4.5)

    def test_work_wakes_the_loop_even_when_the_ticket_raises(self):
        n = queue_night([])
        n.queue.running = {7: "default"}
        n.flow.ticket = mock.Mock(side_effect=RuntimeError("boom"))
        n.stop_night = lambda *a: None
        n.queue.work(issue(7), n.flow.ticket)
        self.assertTrue(n.queue.wake.is_set())
        self.assertEqual(n.queue.running, {})


class Terminal(unittest.TestCase):
    """What `night-flow start` says in the terminal (#17)."""

    def test_outside_a_git_repo_one_line_and_exit_1(self):
        out = Path(tempfile.mkdtemp())
        for cmd in ("start", "review", "report"):
            p = subprocess.run(
                [sys.executable, str(HERE / "night-flow"), cmd],
                check=False,
                cwd=out,
                env={**os.environ, "GIT_CEILING_DIRECTORIES": str(out.parent)},
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.returncode, 1, cmd)
            self.assertEqual(
                p.stderr, f"Run night-flow {cmd} from the root of the repo you want to build\n"
            )

    def test_the_first_lines_say_where_the_log_and_state_are_and_how_to_stop(self):
        n = agent_night(())
        n.run()
        first = "\n".join(n.lines[:2])
        self.assertIn(str(n.state / "night.log"), first)
        self.assertIn(f"state and report in {n.state}", first)
        self.assertIn("Ctrl+C stops the night", first)

    def test_on_a_terminal_one_line_before_the_board_and_every_line_in_the_log(self):
        n = agent_night(())
        del n.log  # the real one: night.log, and the terminal through the view
        n.repo, n.date = "o/app", "2026-12-06"
        n.view = nf.View(live=True, style=nf.Style())
        n.cfg, n.sources = {**n.cfg, "maxFixTries": 1}, {**n.sources, "maxFixTries": "per-repo"}
        n.open_night = lambda: (
            n.log("created night/2026-12-06", not n.view.live)
            or {
                "started": "x",
                "tickets": [],
            }
        )
        printed = []
        n.view.print = printed.append
        with (
            contextlib.redirect_stdout(io.StringIO()),
        ):
            n.run()
        before = printed[: next(i for i, x in enumerate(printed) if "╭" in x)]
        self.assertEqual(
            before,
            [f"log and report: {n.state} · settings: `night-flow config` · Ctrl+C stops the night"],
        )
        log = (n.state / "night.log").read_text()
        for line in nf.settings_lines(n.cfg, n.sources, n.repo):
            self.assertIn(line, log)
        self.assertIn("Ctrl+C stops the night", log)
        self.assertIn("created night/2026-12-06", log)
        self.assertIn("queue: [], cap 1", log)
        self.assertIn("maxFixTries 1 (per-repo)", n.board().settings)

    def full_screen_night(self):
        n = agent_night(())
        del n.log  # the real one: night.log, and the terminal through the view
        n.repo, n.date = "o/app", "2026-12-06"
        n.view = nf.View(live=True, style=nf.Style())
        n.view.draw(["the board"])  # the heartbeat's first draw: the board's screen
        return n

    def test_on_a_terminal_the_night_ends_on_the_old_screen_with_its_summary(self):
        n, out = self.full_screen_night(), io.StringIO()
        with contextlib.redirect_stdout(out):
            n.run()
        out = out.getvalue()
        back = out.rindex("\x1b[?1049l")
        self.assertNotIn("\x1b[H", out[back:])  # nothing drawn on the board's screen after
        self.assertIn("╭─ night 2026-12-06", out[back:])
        self.assertIn("Next: `/night-flow:morning`", out[back:])

    def test_ctrl_c_gives_the_old_screen_back_then_says_what_is_next(self):
        n, out = self.full_screen_night(), io.StringIO()
        n.halt = lambda: ([], [])
        with contextlib.redirect_stdout(out):
            n.stopped_by_you()
        out = out.getvalue()
        back = out.rindex("\x1b[?1049l")
        self.assertIn("No ticket was in flight.", out[back:])
        self.assertIn("Next: `night-flow start --resume`", out[back:])

    def test_piped_every_line_as_before(self):
        n = agent_night(())
        del n.log
        n.repo, n.date = "o/app", "2026-12-06"
        printed = []
        n.view.print = printed.append
        with (
            contextlib.redirect_stdout(io.StringIO()),
        ):
            n.run()
        text = "\n".join(printed)
        self.assertIn("Ctrl+C stops the night", text)
        self.assertIn(nf.settings_lines(n.cfg, n.sources, n.repo)[0], text)
        self.assertIn("queue: []", text)

    def test_a_heartbeat_names_each_running_agent_and_its_minutes(self):
        self.assertLessEqual(nf.HEARTBEAT, 300)
        agents = [
            nf.Agent(3, "build", 100.0, None),
            nf.Agent("night", "review", 400.0, None),
        ]
        self.assertEqual(
            nf.view_lines(agents, {}, {}, 640.0),
            ["#3 build agent running (9 min)", "night review agent running (4 min)"],
        )

    def test_a_heartbeat_while_an_agent_runs(self):
        n = agent_night()
        code = "import time; time.sleep(0.5); " + DONE
        with (
            patch_all("agent_cmd", agent_that(code)),
            patch_all("HEARTBEAT", 0.1),
        ):
            n.run()
        beats = [x for x in n.lines if x.startswith("#1 build agent running (0 s)")]
        self.assertGreaterEqual(len(beats), 2)
        self.assertEqual(n.runner.agents, {})

    def test_ctrl_c_stops_the_agents_and_says_what_was_in_flight(self):
        n = agent_night()
        n.results["1"] = {"title": "Sum", "branch": "ticket/1-sum", "status": "running"}
        pids = []

        class CtrlC(threading.Event):
            def wait(self, timeout=None):  # Ctrl+C once the agent runs
                end = time.time() + 10
                while not n.runner.agents and time.time() < end:
                    time.sleep(0.01)
                pids.extend(n.runner.agents)
                raise KeyboardInterrupt

        n.queue.wake = CtrlC()
        n.queue.candidates = lambda ts: [issue(1)]
        out, err = io.StringIO(), io.StringIO()
        with (
            patch_all("agent_cmd", agent_that("import time; time.sleep(60)")),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(n.run(), 130)
            end = time.time() + 10
            while n.queue.running and time.time() < end:  # the ticket's thread ends quietly
                time.sleep(0.01)
        self.assertEqual(len(pids), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(pids[0], 0)  # the agent is gone
        self.assertIn("Stopped by you", "\n".join(n.lines))
        text = out.getvalue()
        self.assertIn("#1 Sum", text)
        self.assertIn("`night-flow start --resume` continues this night, and runs them again", text)
        self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertEqual(n.results["1"]["reason"], "stopped by you")

    def test_ctrl_c_names_an_open_pr_that_could_still_merge(self):
        n = agent_night()
        n.results["2"] = {"title": "Sum", "branch": "ticket/2-sum", "pr": "https://pr/7"}
        lines = "\n".join(n.stop_lines([2], []))
        self.assertIn("- #2 Sum (PR https://pr/7 is open)", lines)

    def test_ctrl_c_during_the_review_stops_the_review_agent(self):
        # the review runs on the main thread, so Ctrl+C lands inside its claude() call
        n = agent_night(())
        n.results["1"] = {"status": "merged"}
        n.flow.night_review = lambda: n.runner.claude("night", n.wt, "x", "review")
        pids = []

        def ctrl_c():
            end = time.time() + 10
            while not n.runner.agents and time.time() < end:
                time.sleep(0.01)
            pids.extend(n.runner.agents)
            os.kill(os.getpid(), signal.SIGINT)

        threading.Thread(target=ctrl_c, daemon=True).start()
        out = io.StringIO()
        with (
            patch_all("agent_cmd", agent_that("import time; time.sleep(60)")),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(n.run(), 130)
        self.assertEqual(len(pids), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(pids[0], 0)
        self.assertIn("`night-flow review` runs", out.getvalue())

    def test_no_new_agent_starts_after_ctrl_c(self):
        n = agent_night()
        n.stopping = True
        with self.assertRaises(nf.Stopped):
            n.runner.claude(1, n.wt, "x", "build")


class NeverDieSilently(unittest.TestCase):
    def test_an_error_in_the_queue_loop_leaves_a_log_a_report_and_stop_labels(self):
        n = queue_night([1, 2])
        del n.log  # the real one: night.log and the terminal
        n.cap = 2  # both in the default lane: #1 runs, the next queue read fails
        n.base = "night/2026-12-07"
        reads = []

        def candidates(ts):
            reads.append(ts)
            if len(reads) > 1:
                raise KeyError("boom")
            return [issue(1)]

        n.queue.candidates = candidates
        n.flow.ticket = lambda i: threading.Event().wait(2)
        out, err = io.StringIO(), io.StringIO()
        with (
            patch_all("ISSUE_POLL", 0),
            patch_all("POLL", 0.01),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(n.run(), 1)
        log = (n.state / "night.log").read_text()
        self.assertIn("Traceback", log)
        self.assertIn("KeyError: 'boom'", log)
        self.assertNotIn("Traceback", out.getvalue() + err.getvalue())
        self.assertIn(
            "NIGHT STOPPED: unexpected error: 'boom' (traceback in night.log)",
            out.getvalue(),
        )
        self.assertIn(
            "Night stopped: unexpected error: 'boom'", (n.state / "report.md").read_text()
        )
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertIn(("issue", "edit", "1", "--add-label", nf.STOP_LABEL), n.github.calls)


class BudgetCap(unittest.TestCase):
    """#52: a run that hits maxBudgetUsd stops only its ticket."""

    def test_a_ticket_over_budget_stops_alone_and_the_night_goes_on(self):
        n = agent_night((1, 2))
        n.base = "night/2026-12-07"
        build = n.flow.ticket
        n.flow.ticket = lambda i: build(i) if i["number"] == 1 else merged_now(n, 2)
        with patch_all("agent_cmd", agent_printing(BUDGET)):
            n.run()
        self.assertEqual(n.results["1"]["status"], "stopped")
        self.assertEqual(n.results["1"]["reason"], "build agent run hit maxBudgetUsd ($5)")
        self.assertIn("TICKET STOPPED: #1 build agent run hit maxBudgetUsd ($5)", n.lines)
        self.assertEqual(n.results["2"]["status"], "merged")
        self.assertEqual(n.stops, [])
        self.assertIn(("issue", "edit", "1", "--add-label", nf.STOP_LABEL), n.github.calls)

    def test_signed_out_still_stops_the_night(self):
        n = agent_night()
        signed_out = {"is_error": True, "result": "Not logged in · Please run /login"}
        paused = []
        with (
            patch_all("agent_cmd", agent_printing(signed_out)),
            patch_all("pause", paused.append),
            patch_all("claude_signed_in", lambda *a: False),
            self.assertRaises(nf.NightStop) as e,
        ):
            n.runner.claude(1, n.wt, "x", "build")
        self.assertEqual(paused, [nf.AGENT_RETRY])  # it ran once more first
        self.assertIn("Not logged in", str(e.exception))
        self.assertEqual(nf.reason_of(e.exception).kind, "agent-error")

    def test_out_of_credit_stops_the_night_after_the_first_ticket(self):
        # #241: the API key has no credit left, so no ticket can run: one stop, not one per ticket
        n = agent_night([1, 2, 3])
        n.base = "night/2026-12-07"
        started = []
        build = n.flow.ticket

        def build_ticket(i):  # the real one records the ticket as started before any agent runs
            started.append(i["number"])
            n.tickets.start(i["number"])
            build(i)

        n.flow.ticket = build_ticket
        paused = []
        with (
            patch_all("agent_cmd", agent_printing(NO_CREDIT)),
            patch_all("pause", paused.append),
            patch_all("render_report", lambda state: ""),
            patch_all("POLL", 0.02),
        ):
            n.run()
        self.assertEqual(started, [1])
        self.assertEqual(paused, [])  # no second try: credit doesn't come back by itself
        self.assertEqual(len(n.stops), 1)
        self.assertIn("out of credit", n.stops[0])
        self.assertIn("Credit balance is too low", n.stops[0])
        self.assertEqual(n.results["1"]["status"], "stopped")


class UsageLimit(unittest.TestCase):
    """#8: wait out a usage limit that resets within 5 hours, else stop the night."""

    T0 = datetime.datetime(2026, 12, 7, 3, 0)

    def test_the_reset_time_from_rate_limit_info_or_the_text(self):
        at = self.T0
        five = datetime.datetime(2026, 12, 7, 5, 0)
        self.assertEqual(nf.usage_reset(limited(int(five.timestamp())), at), five)
        legacy = {"result": f"Claude AI usage limit reached|{int(five.timestamp())}"}
        self.assertEqual(nf.usage_reset(legacy, at), five)
        for text, want in (
            ("You've hit your limit · resets 5am (Europe/Berlin)", five),
            ("5-hour limit reached ∙ resets 5:30am", five.replace(minute=30)),
            ("Usage limit reached · resets 15:00", five.replace(hour=15)),
            ("You've hit your limit · resets 2am", five.replace(day=8, hour=2)),
            ("You've hit your weekly limit · resets Dec 9, 3pm", five.replace(day=9, hour=15)),
            ("You've hit your limit", None),
            ("You've hit your limit · resets 8", None),
        ):
            self.assertEqual(nf.usage_reset({"result": text}, at), want, text)

    def test_only_a_usage_limit_counts(self):
        self.assertTrue(nf.hit_usage_limit(limited(1)))
        self.assertTrue(
            nf.hit_usage_limit({"result": "You've hit your session limit · resets 5am"})
        )
        self.assertFalse(nf.hit_usage_limit(BUDGET))
        self.assertFalse(nf.hit_usage_limit({"result": "Not logged in · Please run /login"}))

    def night(self):
        n = agent_night()
        n.base = "night/2026-12-07"
        self.clock = [self.T0]

        def pause(seconds):
            self.clock[0] += datetime.timedelta(seconds=seconds)

        for p in (
            patch_all("now", lambda: self.clock[0]),
            patch_all("pause", pause),
        ):
            p.start()
            self.addCleanup(p.stop)
        return n

    def test_a_reset_within_5_hours_waits_and_runs_again(self):
        n = self.night()
        five = int(datetime.datetime(2026, 12, 7, 5, 0).timestamp())
        with patch_all("agent_cmd", agent_printing(limited(five), DONE_OUT)):
            out = n.runner.claude(1, n.wt, "x", "build")
        self.assertEqual(out["status"], "done")
        self.assertIn(
            "#1 build: usage limit, retrying at 05:00; no new ticket starts before", n.lines
        )
        self.assertGreaterEqual(self.clock[0], datetime.datetime(2026, 12, 7, 5, 0))
        self.assertEqual(n.runner.paused_until, datetime.datetime(2026, 12, 7, 5, 0))

    def test_a_reset_too_far_away_stops_the_night(self):
        n = self.night()
        later = int(datetime.datetime(2026, 12, 9, 15, 0).timestamp())
        n.flow.ticket = lambda i: n.runner.claude(1, n.wt, "x", "build")
        with patch_all("agent_cmd", agent_printing(limited(later))):
            n.queue.work(issue(1), n.flow.ticket)
        reason = "usage limit, resets at 15:00, more than 5 h away"
        self.assertEqual(n.stops, [reason])
        self.assertEqual(n.results["1"]["reason"], reason)
        self.assertEqual(self.clock[0], self.T0)  # no wait
        self.assertIn(f"Night stopped: {reason}", nf.render_report(n.state))

    def test_with_no_deadline_a_reset_more_than_5_hours_away_stops_the_night(self):
        n = self.night()
        later = int(datetime.datetime(2026, 12, 9, 15, 0).timestamp())
        with (
            patch_all("agent_cmd", agent_printing(limited(later))),
            self.assertRaises(nf.NightStop) as e,
        ):
            n.runner.claude(1, n.wt, "x", "build")
        self.assertEqual(str(e.exception), "usage limit, resets at 15:00, more than 5 h away")

    def test_no_new_ticket_starts_while_waiting(self):
        n = queue_night([1, 2])  # cap 1: #2 starts when #1 ends, once the pause is over

        def build_ticket(i):
            n.started[i["number"]] = time.time()
            if i["number"] == 1:
                n.runner.paused_until = datetime.datetime.now() + datetime.timedelta(seconds=0.4)
                time.sleep(0.1)
            n.results[str(i["number"])] = {"status": "merged"}

        n.flow.ticket = build_ticket
        with patch_all("POLL", 0.02):
            n.run()
        self.assertGreaterEqual(n.started[2] - n.started[1], 0.35)


class TicketRecordInANight(unittest.TestCase):
    """#143: the night acts on GitHub only when its ticket's transition happened."""

    def test_the_exit_code_counts_a_night_stop_from_an_earlier_start(self):
        n = self.night()
        n.results = {
            "_night": {"stops": ["usage limit, reset time unknown"]},
            "1": {"status": "merged"},
        }
        n.flow.night_review = n.cleanup.clear_worktrees = n.runner.clear_tmp = lambda *a: None
        n.view = nf.View(live=False)
        with patch_all("render_report", lambda state: ""):
            self.assertEqual(n.flow.end(), 1)
        n.results = {"1": {"status": "merged"}}
        with patch_all("render_report", lambda state: ""):
            self.assertEqual(n.flow.end(review=False), 0)

    def test_a_ticket_is_recorded_before_it_is_assigned(self):
        n = self.night()
        n.results = {}
        n.snap = {}

        def assign(*args, **k):  # the process dies as it assigns the ticket
            raise SystemExit("killed")

        n.github = mock.Mock(gh=assign)
        with self.assertRaises(SystemExit):
            n.flow.ticket(issue(7))
        saved = json.loads((n.state / "results.json").read_text())["7"]
        self.assertEqual(saved["status"], "running")
        self.assertTrue(saved["branch"].startswith("ticket/7-"))
        # a resumed night clears it: unassigned, its record dropped, run again from the start
        n.github = mock.Mock()
        n.warn = lambda *a, **k: None
        with patch_all("try_run", mock.Mock()):
            n.cleanup.retry_cut_off()
        n.github.quiet.assert_any_call("issue", "edit", "7", "--remove-assignee", "@me")
        self.assertNotIn("7", json.loads((n.state / "results.json").read_text()))

    def night(self):
        n = fix_night()
        n.state = Path(tempfile.mkdtemp())
        n.results, n.stops = {"1": {"title": "a", "status": "running", "branch": "b"}}, []
        n.view = mock.Mock()
        return n

    def test_after_ctrl_c_a_late_stop_or_merge_keeps_stopped_by_you(self):
        n = self.night()
        n.tickets.stopped_by_you(1)
        n.github = FakeGitHub()
        n.skip(1, nf.Reason("ci", "CI still red"))  # the ticket's thread ends late
        self.assertEqual(n.github.calls, [])  # no comment, no label
        n.flow.ship = mock.Mock(return_value=("https://pr/1", None))  # its PR merged as it stopped
        self.assertFalse(n.tickets.merged(1))
        saved = json.loads((n.state / "results.json").read_text())["1"]
        self.assertEqual((saved["status"], saved["reason"]), ("stopped", nf.BY_YOU))
