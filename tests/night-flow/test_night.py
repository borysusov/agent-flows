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

from fake_github import FakeGitHub
from fake_launch import BUDGET, DONE_OUT, limited
from fakes import (
    BIN,
    agent_night,
    fix_night,
    issue,
    logged,
    merge,
    merged_now,
    most_at_once,
    nf,
    night_state,
    queue_night,
)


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
        n.queue.cap = 2
        n.queue.candidates = lambda ts: [
            issue(t, f"l{t}", solo=t == 3)
            for t in ts
            if str(t) not in n.tickets.data and t not in n.queue.running
        ]
        seen = []  # the tickets running each time one starts

        def build_ticket(i):
            with n.tickets.lock:
                seen.append(sorted(n.queue.running))
            time.sleep(0.05)
            n.tickets.data[str(i.number)] = {"status": "merged"}

        n.flow.ticket = build_ticket
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            n.flow.run()
        self.assertEqual(len(seen), 5)
        self.assertIn([3], seen)
        self.assertTrue(all(3 not in s for s in seen if s != [3]))
        self.assertIn(2, {len(s) for s in seen})  # the others still ran two at a time

    def order(self, waited):
        """The start order of solo #2 among #1, #3 and #4 (cap 2), once a solo ticket that
        waited `waited` seconds or more stops later tickets from going first."""
        n = queue_night([1, 2, 3, 4])
        n.queue.cap = 2
        n.queue.candidates = lambda ts: [
            issue(t, f"l{t}", solo=t == 2)
            for t in ts
            if str(t) not in n.tickets.data and t not in n.queue.running
        ]
        order = []

        def build_ticket(i):
            order.append(i.number)
            time.sleep(0.05)
            n.tickets.data[str(i.number)] = {"status": "merged"}

        n.flow.ticket = build_ticket
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.night_queue, "SOLO_WAIT", waited),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            n.flow.run()
        return order

    def test_later_tickets_go_ahead_of_a_solo_ticket_only_for_a_while(self):
        # #458: after SOLO_WAIT no new ticket starts until the waiting solo ticket has run
        self.assertEqual(sorted(self.order(3600)[:2]), [1, 3])  # the others go first meanwhile
        drained = self.order(0)  # its wait is over: no later ticket starts before it
        self.assertLess(drained.index(2), min(drained.index(3), drained.index(4)))

    def test_a_ticket_that_ends_while_the_queue_is_read_does_not_end_the_night(self):
        """#5 runs; the queue read leaves solo #3 waiting; #5 ends before the loop checks for
        an idle night. #3 must still start."""
        n = queue_night([5, 3])
        n.queue.cap = 2
        n.queue.candidates = lambda ts: [
            issue(t, f"l{t}", solo=t == 3)
            for t in ts
            if str(t) not in n.tickets.data and t not in n.queue.running
        ]
        running5 = threading.Event()

        def build_ticket(i):
            running5.set()
            time.sleep(0.05)
            n.tickets.data[str(i.number)] = {"status": "merged"}

        n.flow.ticket = build_ticket
        queue = n.view.queue

        def queue_then_5_ends(waits):
            queue(waits)
            end = time.time() + 2
            while 3 in waits and running5.is_set() and 5 in n.queue.running and time.time() < end:
                time.sleep(0.005)

        n.view.queue = queue_then_5_ends
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.night_queue, "ISSUE_POLL", 0),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            n.flow.run()
        self.assertEqual(n.tickets.data.get("3"), {"status": "merged", "tmp": "removed"})


class Cap(unittest.TestCase):
    def test_a_fake_night_keeps_to_its_cap(self):
        self.assertEqual(most_at_once(3), 3)
        self.assertEqual(most_at_once(1), 1)


class NotReady(unittest.TestCase):
    def test_the_night_records_why_tickets_wait_and_its_pid(self):
        n = queue_night([1, 2])
        candidates = n.queue.candidates
        n.queue.candidates = lambda ts: [
            issue(2, blocked_by=[(9, "OPEN")]) if c.number == 2 else c for c in candidates(ts)
        ]
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.05),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            n.flow.run()
        self.assertEqual(n.tickets.data["_night"]["notReady"], {"2": "blocked by #9"})
        self.assertEqual(n.tickets.data["_night"]["pid"], os.getpid())


class MergeBesideSolo(unittest.TestCase):
    def test_a_merge_is_recorded_while_a_solo_ticket_builds(self):
        """#246: #1's PR merges while solo #2 builds: its merge is logged and its issue closed
        then, not once #2 ends, and the report times #1 to its merge."""
        n = queue_night([1, 2])
        n.queue.cap, n.queue.parked = 3, set()
        n.queue.candidates = lambda ts: [
            issue(t, f"l{t}", solo=t == 2)
            for t in ts
            if str(t) not in n.tickets.data and t not in n.queue.running
        ]
        solo_builds, recorded = threading.Event(), threading.Event()
        beside_solo = {}  # what happened while #2 was still on the machine

        def log(msg, *a, **k):
            if msg == "#1 merged":
                beside_solo["logged"] = 2 in n.queue.running
            nf.Say.log(n.say, msg, *a, **k)
            if msg == "#1 merged":
                recorded.set()

        def close(args):
            beside_solo["closed"] = 2 in n.queue.running
            return ""

        github = n.github
        github.answers.update({"pr create": "https://pr/1", "issue close": close})

        def build_ticket(i):
            if i.number == 2:  # the solo ticket builds until #1's merge is recorded (or 3 s)
                solo_builds.set()
                recorded.wait(3)
                n.tickets.merged(2)
                n.say.log("#2 merged")
                return
            n.tickets.start(1)
            pr, _ = merge(n, nf.Ticket(1, Path("."), "ticket/1-x", None), {})
            n.flow.ticket_flow.close(1, pr, "")

        n.flow.ticket, n.say.log = build_ticket, log
        n.flow.merging.rebase = mock.Mock(return_value=None)
        n.flow.merging.wait = lambda *a, **k: (solo_builds.wait(3), nf.ci_wait.Merged())[1]
        with (
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.process, "run", lambda *c, cwd=None: "abc"),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            n.flow.run()
        self.assertEqual(beside_solo, {"logged": True, "closed": True})
        order = [line.msg for line in nf.read_log(n.folder.log) if line.msg.endswith(" merged")]
        self.assertEqual(order, ["#1 merged", "#2 merged"])
        took = nf.spans(nf.read_log(n.folder.log))
        self.assertLessEqual(took["1"], took["2"])


class Close(unittest.TestCase):
    """A ticket's PR merged: its merge is logged first, then its issue closed (#476)."""

    def close(self, partial="", **answers):
        n = queue_night([1])
        lines = []
        n.say.log = lambda msg, terminal=True, kind=None: lines.append(msg)
        n.github.log = lines.append  # a night's GitHub logs through its say.log
        n.github.answers.update(answers)
        n.tickets.start(1)
        n.flow.ticket_flow.close(1, "https://pr/1", partial)
        return n, lines

    def test_a_merge_after_a_crash_stopped_its_ticket_names_the_crash(self):
        # #463 review: the merge lands after crashed() gave up waiting and stopped the ticket
        n, lines = queue_night([1]), []
        n.say.log = lambda msg, terminal=True, kind=None: lines.append(msg)
        n.tickets.start(1)
        n.tickets.stopped(1, nf.crash("unexpected error: boom"))
        n.flow.ticket_flow.close(1, "https://pr/1", "")
        (line,) = lines
        self.assertIn("unexpected error: boom", line)
        self.assertNotIn("by you", line)

    def test_a_partial_ticket_s_merge_is_logged_as_merged(self):
        # #484 L1: the timeline and report time it to its merge
        n, lines = self.close("one criterion left")
        self.assertEqual(lines[0], "#1 merged")
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def test_a_failed_issue_close_after_the_merge_is_logged_and_the_ticket_stays_merged(self):
        n, lines = self.close(**{"issue close": nf.GitHubError("gh issue close failed: 502")})
        self.assertEqual(lines[0], "#1 merged")
        self.assertIn("gh issue close failed: 502", lines)
        self.assertEqual(n.tickets.data["1"]["status"], "merged")

    def test_a_failed_comment_on_a_partial_ticket_is_logged(self):
        _, lines = self.close("x", **{"issue comment": nf.GitHubError("gh issue comment: 502")})
        self.assertEqual(lines[0], "#1 merged")
        self.assertIn("gh issue comment: 502", lines)


class QueueReadFails(unittest.TestCase):
    def test_a_failed_queue_read_while_a_ticket_runs_leaves_the_night_going(self):
        n = queue_night([1, 2])
        n.queue.cap, reads = 2, []

        def candidates(ts):
            reads.append(ts)
            if len(reads) == 1:
                return [issue(1)]  # #2 isn't ready yet
            if len(reads) == 2:  # while #1 runs
                raise nf.NetworkError("gh issue view 2 failed: connection refused")
            return [
                issue(t) for t in ts if str(t) not in n.tickets.data and t not in n.queue.running
            ]

        n.queue.candidates = candidates
        with (
            mock.patch.object(nf.night_queue, "ISSUE_POLL", 0),
            mock.patch.object(nf.night_queue, "POLL", 0.01),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(n.flow.run(), 0)
        self.assertEqual(sorted(n.started), [1, 2])  # #2 started on a later read
        self.assertEqual(n.stops.reasons, [])


class GitHubDown(unittest.TestCase):
    def queue_read_fails(self, e):
        """A night of #1 whose queue reads all fail with `e` once #2 ran tonight: return it and
        how many reports its end wrote."""
        n = queue_night([1], results={"2": {"status": "merged"}})
        n.queue.candidates = mock.Mock(side_effect=e)
        reports = []
        with (
            mock.patch.object(nf.end_report, "render_report", lambda s: reports.append(1) or ""),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            n.flow.run()
        return n, len(reports)

    def test_github_refusing_a_queue_read_with_nothing_running_stops_the_night_with_a_report(self):
        n, reports = self.queue_read_fails(nf.GitHubError("gh issue view 1 failed: x"))
        self.assertEqual([r.kind for r in n.stops.reasons], ["github"])
        self.assertIn("gh issue view 1 failed: x", n.stops.reasons[0])
        self.assertEqual(reports, 1)

    def test_github_down_on_a_queue_read_after_a_ticket_ran_ends_the_queue_not_the_night(self):
        # #447: the night's end runs: the second try, the night PR, the report
        n, reports = self.queue_read_fails(nf.NetworkError("GitHub didn't answer for 1 h: x"))
        self.assertEqual(n.stops.reasons, [])
        self.assertEqual(reports, 1)

    def test_a_rate_limit_that_resets_too_late_on_a_queue_read_ends_the_night_with_a_report(self):
        n = queue_night([1])
        late = nf.NightStop(nf.Reason(nf.StopKind.GITHUB, "GitHub rate limit, resets at 10:00"))
        n.queue.candidates = mock.Mock(side_effect=late)
        reports = []
        with (
            mock.patch.object(
                nf.end_report, "render_report", lambda state: reports.append(1) or ""
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            n.flow.run()
        self.assertEqual([r.kind for r in n.stops.reasons], ["github"])
        self.assertEqual(reports, [1])

    def test_while_github_is_down_no_ticket_starts_and_the_board_says_why(self):
        # #447: running tickets go on, none starts until GitHub answers again
        n = queue_night([1])
        n.github.is_down = True
        lines = []
        n.view.doing = lines.append
        snap = {"started": "x", "tickets": [1]}
        self.assertFalse(n.queue.show_pause())
        self.assertEqual(n.queue.try_start(snap, True, {}, n.flow.ticket, False), [])
        self.assertEqual(n.started, {})
        self.assertEqual(lines, ["GitHub isn't answering: no ticket starts until it does"])
        n.github.is_down = False
        self.assertTrue(n.queue.show_pause())


class Waiting(unittest.TestCase):
    def test_a_freed_slot_and_the_review_do_not_wait_for_the_poll(self):
        n = queue_night([1, 2])
        with (
            mock.patch.object(nf.night_queue, "POLL", 5),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
        ):
            t0 = time.time()
            n.flow.run()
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
        n.stops.stop_night = lambda *a: None
        n.queue.work(issue(7), n.flow.ticket)
        self.assertTrue(n.queue.wake.is_set())
        self.assertEqual(n.queue.running, {})


class Terminal(unittest.TestCase):
    """What `night-flow start` says in the terminal (#17)."""

    def test_outside_a_git_repo_one_line_and_exit_1(self):
        out = Path(tempfile.mkdtemp())
        for cmd in ("start", "review", "report"):
            p = subprocess.run(
                [sys.executable, str(BIN / "night-flow"), cmd, "--v1"],
                check=False,
                cwd=out,
                env={**os.environ, "GIT_CEILING_DIRECTORIES": str(out.parent)},
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.returncode, 1, cmd)
            self.assertEqual(
                p.stderr,
                f"Run night-flow {cmd} --v1 from the root of the repo you want to build\n",
            )

    def test_the_next_line_names_resume_then_the_report(self):
        self.assertEqual(
            nf.next_line(" once GitHub answers"),
            "Next: `night-flow start --v1 --resume` continues this night once GitHub answers; "
            "`night-flow report --v1` shows the night so far.",
        )

    def cut_off(self, n):
        """What night `n` prints once GitHub is out of reach as it opens."""
        n.flow.run = mock.Mock(side_effect=nf.NetworkError("GitHub didn't answer"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(nf.Night(n).run(), 1)
        return out.getvalue()

    def test_cut_off_before_its_queue_the_night_says_start_not_resume(self):
        # #484 L10: with no snapshot, --resume finds no night to continue
        text = self.cut_off(queue_night([1]))
        self.assertNotIn("--resume", text)
        self.assertIn("`night-flow start --v1` starts it again once GitHub answers", text)

    def test_cut_off_after_its_queue_the_night_says_resume(self):
        n = queue_night([1])
        n.folder.write_snapshot({"started": "x", "tickets": [1]})
        self.assertIn("`night-flow start --v1 --resume` continues this night", self.cut_off(n))

    def test_the_first_lines_say_where_the_log_and_state_are_and_how_to_stop(self):
        n = agent_night(())
        nf.Night(n).run()
        first = "\n".join(n.lines[:2])
        self.assertIn(str(n.folder.path / "night.log"), first)
        self.assertIn(f"state and report in {n.folder.path}", first)
        self.assertIn("Ctrl+C stops the night", first)

    def test_on_a_terminal_one_line_before_the_board_and_every_line_in_the_log(self):
        sources = {**dict.fromkeys(nf.DEFAULTS, "default"), "maxFixTries": "per-repo"}
        n = agent_night(
            (),
            repo="o/app",
            view=nf.View(live=True, style=nf.Style()),
            cfg={"maxFixTries": 1},
            sources=sources,
        )
        del n.say.log  # the real one: night.log, and the terminal through the view
        n.opener.open = lambda: (
            n.say.log("created night/2026-12-06", not n.view.live)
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
            nf.Night(n).run()
        before = printed[: next(i for i, x in enumerate(printed) if "╭" in x)]
        self.assertEqual(
            before,
            [
                f"log and report: {n.folder.path} · settings: `night-flow config --v1` · "
                "Ctrl+C stops the night"
            ],
        )
        log = (n.folder.path / "night.log").read_text()
        for line in nf.settings_lines(n.of.cfg, n.of.sources, n.of.repo):
            self.assertIn(line, log)
        self.assertIn("Ctrl+C stops the night", log)
        self.assertIn("created night/2026-12-06", log)
        self.assertIn("queue: [], cap 1", log)
        self.assertIn("maxFixTries 1 (per-repo)", n.board.board().settings)

    def full_screen_night(self):
        n = agent_night((), repo="o/app", view=nf.View(live=True, style=nf.Style()))
        del n.say.log  # the real one: night.log, and the terminal through the view
        n.view.draw(["the board"])  # the heartbeat's first draw: the board's screen
        return nf.Night(n)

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
        self.assertIn("Next: `night-flow start --v1 --resume`", out[back:])

    def test_ctrl_c_stops_the_gh_and_git_calls_running(self):
        # each runs in a group of its own, which the terminal's Ctrl+C doesn't reach (#464)
        n = agent_night((), repo="o/app")
        with mock.patch.object(nf.process, "stop_calls") as stop_calls:
            nf.Night(n).halt()
        stop_calls.assert_called_once_with()

    def test_piped_every_line_as_before(self):
        n = agent_night((), repo="o/app")
        del n.say.log
        printed = []
        n.view.print = printed.append
        with (
            contextlib.redirect_stdout(io.StringIO()),
        ):
            nf.Night(n).run()
        text = "\n".join(printed)
        self.assertIn("Ctrl+C stops the night", text)
        self.assertIn(nf.settings_lines(n.of.cfg, n.of.sources, n.of.repo)[0], text)
        self.assertIn("queue: []", text)

    def test_a_heartbeat_names_each_running_agent_and_its_minutes(self):
        self.assertLessEqual(nf.HEARTBEAT, 300)
        agents = [
            nf.Agent(3, "build", 100.0, None),
            nf.Agent("night", "review", 400.0, None),
        ]
        self.assertEqual(
            nf.view_lines(agents, {}, {}, 640.0),
            ["#3 code agent running (9 min)", "night review agent running (4 min)"],
        )

    def test_a_heartbeat_while_an_agent_runs(self):
        n = agent_night()
        code = "import time; time.sleep(0.5); " + DONE
        with (
            mock.patch.object(nf.agent_run, "agent_cmd", agent_that(code)),
            mock.patch.object(nf.board, "HEARTBEAT", 0.1),
        ):
            nf.Night(n).run()
        beats = [x for x in n.lines if x.startswith("#1 code agent running (0 s)")]
        self.assertGreaterEqual(len(beats), 2)
        self.assertEqual(n.agent_runs.launch.agents, {})

    def test_ctrl_c_stops_the_agents_and_says_what_was_in_flight(self):
        n = agent_night()
        n.tickets.data["1"] = {"title": "Sum", "branch": "ticket/1-sum", "status": "running"}
        pids = []

        class CtrlC(threading.Event):
            def wait(self, timeout=None):  # Ctrl+C once the agent runs
                end = time.time() + 10
                while not n.agent_runs.launch.agents and time.time() < end:
                    time.sleep(0.01)
                pids.extend(n.agent_runs.launch.agents)
                raise KeyboardInterrupt

        n.queue.wake = CtrlC()
        n.queue.candidates = lambda ts: [issue(1)]
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(nf.agent_run, "agent_cmd", agent_that("import time; time.sleep(60)")),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(nf.Night(n).run(), 130)
            end = time.time() + 10
            while n.queue.running and time.time() < end:  # the ticket's thread ends quietly
                time.sleep(0.01)
        self.assertEqual(len(pids), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(pids[0], 0)  # the agent is gone
        self.assertIn("Stopped by you", "\n".join(n.lines))
        text = out.getvalue()
        self.assertIn("#1 Sum", text)
        self.assertIn(
            "`night-flow start --v1 --resume` continues this night, and runs them again", text
        )
        self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertEqual(n.tickets.data["1"]["reason"], "stopped by you")

    def test_ctrl_c_names_an_open_pr_that_could_still_merge(self):
        n = agent_night()
        n.tickets.data["2"] = {"title": "Sum", "branch": "ticket/2-sum", "pr": "https://pr/7"}
        lines = "\n".join(nf.Night(n).stop_lines([2], []))
        self.assertIn("- #2 Sum (PR https://pr/7 is open)", lines)

    def test_ctrl_c_during_the_review_stops_the_review_agent(self):
        # the review runs on the main thread, so Ctrl+C lands inside its claude() call
        n = agent_night(())
        n.tickets.data["1"] = {"status": "merged"}
        n.flow.night_review = lambda: n.agent_runs.ask(
            nf.Ticket("night", n.wt, None, None), "x", "review"
        )
        pids = []

        def ctrl_c():
            end = time.time() + 10
            while not n.agent_runs.launch.agents and time.time() < end:
                time.sleep(0.01)
            pids.extend(n.agent_runs.launch.agents)
            os.kill(os.getpid(), signal.SIGINT)

        threading.Thread(target=ctrl_c, daemon=True).start()
        out = io.StringIO()
        with (
            mock.patch.object(nf.agent_run, "agent_cmd", agent_that("import time; time.sleep(60)")),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(nf.Night(n).run(), 130)
        self.assertEqual(len(pids), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(pids[0], 0)
        self.assertIn("`night-flow review --v1` runs", out.getvalue())

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "no SIGHUP on Windows")
    def test_a_hang_up_stops_the_agents_and_leaves_the_ticket_to_resume(self):
        # #499: each agent runs in a session of its own, so the hang-up never reaches it
        self.addCleanup(signal.signal, signal.SIGHUP, signal.getsignal(signal.SIGHUP))
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        n = agent_night()
        n.tickets.data["1"] = {"title": "Sum", "branch": "ticket/1-sum", "status": "running"}
        pids = []

        class HangUp(threading.Event):
            def wait(self, timeout=None):  # the terminal closes once the agent runs
                end = time.time() + 10
                while not n.agent_runs.launch.agents and time.time() < end:
                    time.sleep(0.01)
                pids.extend(n.agent_runs.launch.agents)
                os.kill(os.getpid(), signal.SIGHUP)

        n.queue.wake = HangUp()
        n.queue.candidates = lambda ts: [issue(1)]
        with (
            mock.patch.object(nf.agent_run, "agent_cmd", agent_that("import time; time.sleep(60)")),
            mock.patch.object(nf.cli, "quiet_output"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            night = nf.Night(n)
            nf.cli.hang_up_as_ctrl_c(night)
            self.assertEqual(night.run(), 130)
            end = time.time() + 10
            while n.queue.running and time.time() < end:
                time.sleep(0.01)
        self.assertEqual(len(pids), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(pids[0], 0)  # the agent is gone
        self.assertEqual(n.tickets.data["1"]["reason"], "stopped: the terminal closed")
        self.assertEqual([k for k, _ in n.tickets.cut_off()], ["1"])  # --resume runs it
        self.assertIn("Stopped: the terminal closed", "\n".join(n.lines))
        self.assertNotIn("Stopped by you", "\n".join(n.lines))

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "no SIGHUP on Windows")
    def test_a_second_hang_up_cant_cut_the_stop_short(self):
        # a closing terminal often sends two: the second lands before the stop ignores signals
        self.addCleanup(signal.signal, signal.SIGHUP, signal.getsignal(signal.SIGHUP))
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        n = agent_night((), repo="o/app")
        night = nf.Night(n)
        n.flow.run = lambda: os.kill(os.getpid(), signal.SIGHUP)
        stop = night.stopped_by_you
        night.stopped_by_you = lambda: os.kill(os.getpid(), signal.SIGHUP) or stop()
        with (
            mock.patch.object(nf.process, "stop_calls") as stop_calls,
            mock.patch.object(nf.cli, "quiet_output"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            nf.cli.hang_up_as_ctrl_c(night)
            self.assertEqual(night.run(), 130)
        stop_calls.assert_called_once_with()  # the night halted
        self.assertIn("Stopped: the terminal closed", "\n".join(n.lines))

    def test_after_a_hang_up_each_ticket_in_flight_says_the_terminal_closed(self):
        # #504: the same cause as night.log's "Stopped: the terminal closed", and still resumable
        state = night_state({"1": {"title": "Sum", "status": "running"}})
        n = fix_night(state=state)
        night = nf.Night(n)
        night.hung_up, night.halt = True, lambda: ([], [1])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(night.stopped_by_you(), 130)
        self.assertEqual(n.tickets.get(1)["reason"], "stopped: the terminal closed")
        self.assertEqual([k for k, _ in n.tickets.cut_off()], ["1"])  # --resume runs it again
        report = nf.render_report(state)
        self.assertIn(
            "stopped: the terminal closed; `night-flow start --v1 --resume` runs it again", report
        )
        self.assertIn("## Gaps\n\nNone", report)  # the owner's terminal, not night-flow's gap

    def test_no_new_agent_starts_after_ctrl_c(self):
        n = agent_night()
        n.stops.ctrl_c = True
        with self.assertRaises(nf.Stopped):
            n.agent_runs.ask(nf.Ticket(1, n.wt, None, None), "x", "build")


class BudgetCap(unittest.TestCase):
    """#52: a run that hits maxBudgetUsd stops only its ticket."""

    def test_a_ticket_over_budget_stops_alone_and_the_night_goes_on(self):
        n = agent_night((1, 2))
        build = n.flow.ticket
        n.flow.ticket = lambda i: build(i) if i.number == 1 else merged_now(n, 2)
        with mock.patch.object(nf.agent_run, "agent_cmd", agent_printing(BUDGET)):
            n.flow.run()
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")
        self.assertEqual(n.tickets.data["1"]["reason"], "code agent run hit maxBudgetUsd ($5)")
        self.assertIn("TICKET STOPPED: #1 code agent run hit maxBudgetUsd ($5)", n.lines)
        self.assertEqual(n.tickets.data["2"]["status"], "merged")
        self.assertEqual(n.stops.reasons, [])
        self.assertIn(("issue", "edit", "1", "--add-label", nf.STOP_LABEL), n.github.calls)

    def test_signed_out_still_stops_the_night(self):
        n = agent_night()
        signed_out = {"is_error": True, "result": "Not logged in · Please run /login"}
        paused = []
        with (
            mock.patch.object(nf.agent_run, "agent_cmd", agent_printing(signed_out)),
            mock.patch.object(nf.process, "pause", paused.append),
            mock.patch.object(nf.agent_run, "claude_signed_in", lambda *a: False),
            self.assertRaises(nf.NightStop) as e,
        ):
            n.agent_runs.ask(nf.Ticket(1, n.wt, None, None), "x", "build")
        self.assertEqual(paused, [nf.AGENT_RETRY])  # it ran once more first
        self.assertIn("Not logged in", str(e.exception))
        self.assertEqual(nf.reason_of(e.exception).kind, "agent-error")

    def test_out_of_credit_stops_the_night_after_the_first_ticket(self):
        # #241: the API key has no credit left, so no ticket can run: one stop, not one per ticket
        n = agent_night([1, 2, 3])
        started = []
        build = n.flow.ticket

        def build_ticket(i):  # the real one records the ticket as started before any agent runs
            started.append(i.number)
            n.tickets.start(i.number)
            build(i)

        n.flow.ticket = build_ticket
        paused = []
        with (
            mock.patch.object(nf.agent_run, "agent_cmd", agent_printing(NO_CREDIT)),
            mock.patch.object(nf.process, "pause", paused.append),
            mock.patch.object(nf.end_report, "render_report", lambda state: ""),
            mock.patch.object(nf.night_queue, "POLL", 0.02),
        ):
            n.flow.run()
        self.assertEqual(started, [1])
        self.assertEqual(paused, [])  # no second try: credit doesn't come back by itself
        self.assertEqual(len(n.stops.reasons), 1)
        self.assertIn("out of credit", n.stops.reasons[0])
        self.assertIn("Credit balance is too low", n.stops.reasons[0])
        self.assertEqual(n.tickets.data["1"]["status"], "stopped")


class UsageLimit(unittest.TestCase):
    """#8: wait out a usage limit that resets within 5 hours, else stop the night."""

    T0 = datetime.datetime(2026, 12, 7, 3, 0)

    def setUp(self):
        self.clock = [self.T0]  # now(): the night's waits move it on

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

        def pause(seconds):
            self.clock[0] += datetime.timedelta(seconds=seconds)

        for p in (
            mock.patch.object(nf.process, "now", lambda: self.clock[0]),
            mock.patch.object(nf.process, "now", lambda: self.clock[0]),  # too_late()
            mock.patch.object(nf.process, "pause", pause),
        ):
            p.start()
            self.addCleanup(p.stop)
        return n

    def test_a_reset_within_5_hours_waits_and_runs_again(self):
        n = self.night()
        five = int(datetime.datetime(2026, 12, 7, 5, 0).timestamp())
        with mock.patch.object(nf.agent_run, "agent_cmd", agent_printing(limited(five), DONE_OUT)):
            out = n.agent_runs.ask(nf.Ticket(1, n.wt, None, None), "x", "build")
        self.assertEqual(out["status"], "done")
        self.assertIn(
            "#1 code agent: usage limit, retrying at 05:00; no new ticket starts before", n.lines
        )
        self.assertGreaterEqual(self.clock[0], datetime.datetime(2026, 12, 7, 5, 0))
        self.assertEqual(n.agent_runs.paused_until, datetime.datetime(2026, 12, 7, 5, 0))

    def test_a_reset_too_far_away_stops_the_night(self):
        n = self.night()
        later = int(datetime.datetime(2026, 12, 9, 15, 0).timestamp())
        n.flow.ticket = lambda i: n.agent_runs.ask(nf.Ticket(1, n.wt, None, None), "x", "build")
        with mock.patch.object(nf.agent_run, "agent_cmd", agent_printing(limited(later))):
            n.queue.work(issue(1), n.flow.ticket)
        reason = "usage limit, resets at 15:00, more than 5 h away"
        self.assertEqual(n.stops.reasons, [reason])
        self.assertEqual(n.tickets.data["1"]["reason"], reason)
        self.assertEqual(self.clock[0], self.T0)  # no wait
        self.assertIn(f"Night stopped: {reason}", nf.render_report(n.folder.path))

    def test_with_no_deadline_a_reset_more_than_5_hours_away_stops_the_night(self):
        n = self.night()
        later = int(datetime.datetime(2026, 12, 9, 15, 0).timestamp())
        with (
            mock.patch.object(nf.agent_run, "agent_cmd", agent_printing(limited(later))),
            self.assertRaises(nf.NightStop) as e,
        ):
            n.agent_runs.ask(nf.Ticket(1, n.wt, None, None), "x", "build")
        self.assertEqual(str(e.exception), "usage limit, resets at 15:00, more than 5 h away")

    def test_no_new_ticket_starts_while_waiting(self):
        n = queue_night([1, 2])  # cap 1: #2 starts when #1 ends, once the pause is over

        def build_ticket(i):
            n.started[i.number] = time.time()
            if i.number == 1:
                n.agent_runs.paused_until = datetime.datetime.now() + datetime.timedelta(
                    seconds=0.4
                )
                time.sleep(0.1)
            n.tickets.data[str(i.number)] = {"status": "merged"}

        n.flow.ticket = build_ticket
        with mock.patch.object(nf.night_queue, "POLL", 0.02):
            n.flow.run()
        self.assertGreaterEqual(n.started[2] - n.started[1], 0.35)


class StopInTheEnd(unittest.TestCase):
    """#504: `--resume` after a stop during the night's end goes on from the chore it cut off,
    with no second night review."""

    CHORES = ("clean_stopped", "clear_worktrees", "clear_labels", "person_commits")

    def start(self, state, ran, cut=None):
        """One start of the night in `state` with #1 merged, at its end: each review, night PR
        CI and chore it runs goes to `ran`; the one named `cut` is where Ctrl+C lands."""
        n = fix_night(state=state)
        n.tickets.note_night(pid=os.getpid())
        if not n.tickets.get(1):
            merged_now(n, 1, title="a")
        review = n.flow.review_flow
        review.open_night_worktree = lambda: None
        review.review_and_fix = lambda wt: ran.append("review")
        n.flow.night_pr.open = lambda: "https://pr/night"
        n.flow.night_pr.to_green = lambda *a: ran.append("night CI")

        def chore(name):
            def do(*a):
                if name == cut:
                    raise KeyboardInterrupt
                ran.append(name)

            return do

        for name in self.CHORES:
            setattr(n.cleanup, name, chore(name))
        n.agent_runs.clear_tmp = chore("clear_tmp")
        n.end_report.branch_state = lambda tickets: None
        n.end_report.describe = lambda tickets: ran.append("describe")
        n.end_report.write = lambda tickets, stops: 0
        return n

    def test_resume_after_a_stop_in_a_chore_goes_on_from_it_without_a_second_review(self):
        state, first, second = Path(tempfile.mkdtemp()) / "2026-12-06", [], []
        with self.assertRaises(KeyboardInterrupt):
            self.start(state, first, cut="person_commits").flow.end()
        self.assertEqual(first, ["review", "night CI", *self.CHORES[:3]])
        self.assertEqual(self.start(state, second).flow.end(), 0)
        self.assertEqual(second, ["person_commits", "clear_tmp", "describe"])

    def test_a_resumed_start_that_merges_a_new_ticket_runs_the_whole_end_again(self):
        # a ticket merged after the end began needs the review, the undoing and the description
        state, first, second = Path(tempfile.mkdtemp()) / "2026-12-06", [], []
        with self.assertRaises(KeyboardInterrupt):
            self.start(state, first, cut="person_commits").flow.end()
        n = self.start(state, second)
        merged_now(n, 7, title="unblocked")  # the resumed queue merges #7
        self.assertEqual(n.flow.end(), 0)
        self.assertEqual(second, ["review", "night CI", *self.CHORES, "clear_tmp", "describe"])

    def test_a_crash_s_end_records_no_chore_done(self):
        # its report ends the night: nothing is left for a resume
        state, ran = Path(tempfile.mkdtemp()) / "2026-12-06", []
        n = self.start(state, ran)
        n.stops.ctrl_c = True
        self.assertEqual(n.flow.end(review=False), 0)
        self.assertEqual(ran, [*self.CHORES, "clear_tmp", "describe"])
        self.assertNotIn("endDone", n.tickets.night)

    def test_resume_after_a_stop_in_the_night_pr_ci_runs_only_that_ci_again(self):
        state, first, second = Path(tempfile.mkdtemp()) / "2026-12-06", [], []
        n = self.start(state, first)
        n.flow.night_pr.to_green = mock.Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            n.flow.end()
        self.assertEqual(first, ["review"])
        self.assertEqual(self.start(state, second).flow.end(), 0)
        self.assertEqual(second, ["night CI", *self.CHORES, "clear_tmp", "describe"])


class MergeCutShort(unittest.TestCase):
    """#504: a ticket inside its merge as the night stops has its PR read before it is
    recorded."""

    PR = "https://github.com/o/r/pull/"

    def night(self, states, *tickets):
        """A Night whose `tickets` each have PR 1N, are inside their merge and running; each
        `pr view` answers the next of `states` ("not json" is gh printing garbage). Its log
        lines go to n.lines, and time moves only by its sleeps (n.slept)."""
        answers = iter(states)

        def view(args):
            state = next(answers, states[-1])
            return state if state == "not json" else {"state": state}

        github = FakeGitHub({"pr view": view})
        n = fix_night(state=Path(tempfile.mkdtemp()) / "2026-12-06", github=github)
        logged(n)
        for t in tickets:
            n.tickets.start(t, title=f"t{t}", branch=f"ticket/{t}-t", pr=f"{self.PR}1{t}")
            n.flow.merging.inside_merge(t, True)
        n.slept, now = [], [0.0]
        for name, value in (
            ("clock", lambda: now[0]),
            ("pause", lambda s: n.slept.append(s) or now.__setitem__(0, now[0] + s)),
        ):
            p = mock.patch.object(nf.process, name, value)
            p.start()
            self.addCleanup(p.stop)
        return n, nf.Night(n)

    def test_a_merge_the_ticket_thread_already_recorded_is_left_as_it_is(self):
        n, night = self.night(["MERGED"], 1)
        n.tickets.merged(1)  # its thread got the answer and closed it first
        self.assertEqual(night.not_merged([1]), [])
        self.assertEqual(n.github.sent("issue"), [])  # no second close
        self.assertFalse(any("stays" in x for x in n.lines), n.lines)

    def test_all_tickets_inside_their_merge_share_one_wait(self):
        n, night = self.night(["OPEN"], 1, 2)
        self.assertEqual(night.not_merged([1, 2]), [1, 2])
        self.assertLessEqual(sum(n.slept), nf.LANDED_WAIT)

    def test_a_merged_one_drops_its_kept_work_and_garbage_from_gh_is_not_merged(self):
        n, night = self.night(["OPEN", "MERGED"], 1)
        n.flow.ticket_flow.kept_work.keep(1, {"branch": "ticket/1-t"})
        self.assertEqual(night.not_merged([1]), [])
        self.assertEqual(n.tickets.get(1)["status"], "merged")
        self.assertNotIn("1", n.flow.ticket_flow.kept_work.all())
        n, night = self.night(["not json"], 2)
        self.assertEqual(night.not_merged([2]), [2])

    def test_a_crash_records_a_merge_it_cut_short_as_merged(self):
        n, night = self.night(["MERGED"], 1)
        n.queue.running = {1: ""}
        n.flow.end = lambda review=True: 1
        with mock.patch.object(nf.night, "SETTLE", 0):
            self.assertEqual(night.crashed(KeyError("boom")), 1)
        self.assertEqual(n.tickets.get(1)["status"], "merged")
        self.assertEqual(n.github.sent("issue edit 1 --add-label"), [])


class TicketRecordInANight(unittest.TestCase):
    """#143: the night acts on GitHub only when its ticket's transition happened."""

    def test_the_exit_code_counts_a_night_stop_from_an_earlier_start(self):
        results = {
            "_night": {"stops": ["usage limit, reset time unknown"]},
            "1": {"status": "merged"},
        }
        self.assertEqual(self.end(results, review=True), 1)
        self.assertEqual(self.end({"1": {"status": "merged"}}, review=False), 0)

    def end(self, results, review):
        """The exit code of the end of a night with `results`, with no review, cleanup or
        report text."""
        n = fix_night(results=results, view=nf.View(live=False))
        n.flow.night_review = n.cleanup.clear_worktrees = n.agent_runs.clear_tmp = lambda *a: None
        n.end_report.branch_state = lambda tickets: None
        with mock.patch.object(nf.end_report, "render_report", lambda state: ""):
            return n.flow.end(review=review)

    def test_a_ticket_is_recorded_before_it_is_assigned(self):
        def assign(*args, **k):  # the process dies as it assigns the ticket
            raise SystemExit("killed")

        github = mock.Mock(gh=assign)
        n = self.night(results={}, github=github)
        n.opener.snap = {}
        with self.assertRaises(SystemExit):
            n.flow.ticket(issue(7))
        saved = json.loads((n.state / "results.json").read_text())["7"]
        self.assertEqual(saved["status"], "running")
        self.assertTrue(saved["branch"].startswith("ticket/7-"))
        # a resumed night clears it: unassigned, its record dropped, run again from the start
        github.reset_mock()
        n.say.warn = lambda *a, **k: None
        with (
            mock.patch.object(nf.process, "try_run", mock.Mock()),
            mock.patch.object(nf.process, "try_run", mock.Mock()),
        ):
            n.cleanup.retry_cut_off()
        github.try_gh.assert_any_call("issue", "edit", "7", "--remove-assignee", "@me")
        self.assertNotIn("7", json.loads((n.state / "results.json").read_text()))

    def night(self, results=None, github=None):
        if results is None:
            results = {"1": {"title": "a", "status": "running", "branch": "b"}}
        n = fix_night(state=Path(tempfile.mkdtemp()), results=results, github=github)
        n.state = n.folder.path
        return n

    def test_after_ctrl_c_a_late_stop_or_merge_keeps_stopped_by_you(self):
        n = self.night()
        n.tickets.stopped_by_you(1)
        n.stops.stop_ticket(
            1, nf.Reason(nf.StopKind.CI, "CI still red")
        )  # the ticket's thread ends late
        self.assertEqual(n.github.calls, [])  # no comment, no label
        n.flow.merging.run = mock.Mock(
            return_value=("https://pr/1", None)
        )  # its PR merged as it stopped
        self.assertFalse(n.tickets.merged(1))
        saved = json.loads((n.state / "results.json").read_text())["1"]
        self.assertEqual((saved["status"], saved["reason"]), ("stopped", nf.BY_YOU))


if __name__ == "__main__":
    unittest.main()
