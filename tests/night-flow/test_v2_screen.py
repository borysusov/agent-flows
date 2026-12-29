"""The live screen (`night-flow start` in a terminal), driven by the night's
events through a fake terminal: what each frame shows, and the terminal given back."""

import io
import os
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import fakes  # noqa: F401  # it puts bin/ on the path
from fake_night import world_of
from fake_outside import FakeOutside, night_v2
from fake_repo import cloned
from fakes import T0, FakeClock, ev
from nf import cli, night, outside, report, screen
from nf import frame as frames
from test_v2_cli import no_gh
from test_v2_resume import agent, cut_when

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
HOME = "\x1b[H"  # each frame starts at the screen's top left


class FakeTerminal(io.StringIO):
    """A terminal in memory: what was written to it, and a fixed size."""

    def __init__(self, cols=80, rows=30):
        super().__init__()
        self.cols, self.rows = cols, rows

    def isatty(self):
        return True

    def size(self):
        return self.cols, self.rows


def frame(term):
    """The last frame drawn on `term`, as its plain lines."""
    return ANSI.sub("", term.getvalue().split(HOME)[-1]).split("\n")


def text(term):
    return "\n".join(frame(term))


BOLD, RED, GREEN = "1", "31", "32"  # the numbers of a terminal's style codes


def styled(term):
    """What was written to `term` since its last frame began, line by line: each character
    that shows, with the numbers of the style codes in force on it."""
    lines, on = [[]], frozenset()
    drawn = re.split(r"(\x1b\[[0-9;?]*[A-Za-z])", term.getvalue().split(HOME)[-1])
    for part in drawn:
        if ANSI.fullmatch(part):
            if part.endswith("m"):
                codes = part[2:-1].split(";")
                on = frozenset() if codes == ["0"] else on | set(codes)
            continue
        for c in part:
            if c == "\n":
                lines.append([])
            elif c != " ":
                lines[-1].append((c, on))
    return lines


def opened(test, cols=80, rows=30, clock=None):
    """A screen on a fake terminal, opened, with no redraw thread: the test draws its frames."""
    term, clock = FakeTerminal(cols, rows), clock or FakeClock(1_000_000.0)
    shown = screen.Screen(term, term.size, clock.now, every=None)
    shown.open()
    test.addCleanup(shown.close)
    return term, shown, clock


def queued(*numbers):
    return [ev(n, "queued", title=f"t{n} title") for n in numbers]


def seen(shown, events):
    for e in events:
        shown.see(e)


def line_of(term, start):
    """The frame's line that starts with `start` once its indent is stripped."""
    found = [x for x in frame(term) if x.strip().startswith(start)]
    assert found, f"no line starts with {start!r} in:\n{text(term)}"
    return found[0]


OPENED = [ev("night", "opened", branch="night/x", repo="o/app", start="abc1234")]
# tonight's queue of four: #1 merged, #2 stopped, #3 running its review, #4 waiting
NIGHT = [
    *OPENED,
    *queued(1, 2, 3, 4),
    ev(1, "started", 0),
    ev(1, "code agent done", 300, cost=0.54, words="built"),
    ev(1, "merged", 480, pr="https://github.com/o/app/pull/7"),
    ev(2, "started", 500),
    ev(2, "stopped", 600, words="the ticket review's findings stand after 2 fix tries:\n1. x"),
    ev(3, "started", 700),
    ev(3, "tests written", 800, commits=2),
    ev(3, "code agent done", 900, words="built", cost=0.5),
]


class Opening(unittest.TestCase):
    def test_it_clears_the_terminal_and_shows_the_header_and_a_spinner_at_once(self):
        term, _, _ = opened(self)
        self.assertIn("\x1b[?1049h", term.getvalue())  # a screen of its own
        self.assertIn("\x1b[?25l", term.getvalue())  # no cursor
        lines = frame(term)
        self.assertTrue(lines[0].startswith("night-flow"), lines[0])
        self.assertTrue(any(c in text(term) for c in screen.frame.SPINNER), text(term))


class Frame(unittest.TestCase):
    def test_a_merged_tickets_time_ends_at_its_merge_not_at_its_labels_removal(self):
        term, shown, _ = opened(self)
        seen(shown, [*NIGHT, ev(1, "label off", 4080)])
        shown.draw()
        self.assertIn(" 8m ·", line_of(term, "✓ #1"))

    def test_the_sections_come_in_order_with_no_boxes_or_border_lines(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        heads = ["progress", "tickets", "now", "recent"]
        lines = frame(term)
        at = [lines.index(h) for h in heads]
        self.assertEqual(at, sorted(at))
        self.assertTrue(lines[0].startswith("night-flow  o/app"), lines[0])
        footer = [x for x in lines if x.strip()][-1]
        self.assertTrue(footer.startswith("ctrl+c stop · --resume to go on"), footer)
        self.assertTrue(footer.endswith("log: events.jsonl"), footer)
        self.assertFalse(set("│─┌┐└┘├┤═║╭╮╰╯") & set(text(term)))

    def test_every_line_fits_the_width_and_right_edges_line_up(self):
        term, shown, _ = opened(self, cols=72)
        seen(shown, NIGHT)
        lines = frame(term)
        self.assertTrue(all(len(x) <= 72 for x in lines), text(term))
        for right in ("$1.04", "$0.54", "review", "events.jsonl"):
            line = [x for x in lines if x.endswith(right)]
            self.assertEqual(len(line[0]), 72, line)

    def test_the_header_gives_the_time_since_it_opened_and_the_cost(self):
        term, shown, clock = opened(self)
        seen(shown, NIGHT)
        clock.at += 6120
        shown.draw()
        self.assertRegex(frame(term)[0], r"\d\d:\d\d · 1h 42m · \$1\.04$")

    def test_progress_counts_each_kind_of_ticket(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        self.assertIn("2 of 4 done", text(term))
        counts = line_of(term, "✓ 1 merged")
        for said in ("\u00d7 1 stopped", "1 running", "· 1 waiting"):
            self.assertIn(said, counts)

    def test_a_merged_ticket_shows_its_time_and_cost(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        line = line_of(term, "✓ #1")
        self.assertTrue(line.endswith("8m · $0.54"), line)

    def test_a_stopped_ticket_shows_its_reason_short(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        line = line_of(term, "\u00d7 #2")
        self.assertTrue(line.endswith("the ticket review's findings stand after 2 fix tries"), line)

    def test_the_running_ticket_shows_its_step_and_a_waiting_one_its_title(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        running = next(x for x in frame(term) if "#3 t3 title" in x)
        self.assertTrue(running.endswith("review"), running)
        self.assertIn(running.strip()[0], screen.frame.SPINNER)
        self.assertEqual(line_of(term, "· #4").strip(), "· #4 t4 title")

    def test_text_to_read_is_in_the_terminals_own_color_and_only_the_signs_are_green_or_red(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        shown.close()  # the summary it leaves too
        shown.close()  # its summary stays in the owner's own terminal
        colored = {(c, code) for line in styled(term) for c, on in line for code in on - {BOLD}}
        self.assertEqual(colored, {("✓", GREEN), ("\u00d7", RED)})

    def test_only_what_is_running_is_bold(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        bold = ["".join(c for c, on in line if BOLD in on) for line in styled(term)]
        spin = next(x for x in frame(term) if "#3 t3 title" in x).strip()[0]
        said = [spin, f"{spin}#3t3titlereview", "#3t3title0s", f"{spin}review"]
        self.assertEqual([x for x in bold if x], said)

    def test_now_shows_the_running_ticket_its_steps_and_what_its_step_does(self):
        term, shown, clock = opened(self)
        seen(
            shown,
            [
                *NIGHT,
                ev(
                    3,
                    "reviewed",
                    1000,
                    status="done",
                    found=2,
                    head="def5678",
                    findings=["a", "b"],
                    cost=0.2,
                ),
            ],
        )
        clock.at += 1252
        shown.draw()
        lines = frame(term)
        now = lines[lines.index("now") + 1 :][:3]
        self.assertTrue(now[0].strip().startswith("#3 t3 title"), now[0])
        self.assertTrue(now[0].endswith("9m 12s"), now[0])
        self.assertRegex(now[1], r"✓ tests → ✓ code → ✓ review → . fix → CI → merge")
        self.assertIn("the review fix agent fixes the review's findings", now[2])

    def test_now_gives_the_pr_once_it_is_open(self):
        term, shown, _ = opened(self)
        pr = ev(3, "PR opened", 1000, pr="https://github.com/o/app/pull/19")
        seen(shown, [*NIGHT, ev(3, "pushed", 990, branch="ticket/3", head="def5678"), pr])
        lines = frame(term)
        first = lines[lines.index("now") + 1]
        self.assertIn("PR #19 · ", first)
        self.assertIn("waiting for CI on def5678", lines[lines.index("now") + 3])

    def test_recent_shows_the_latest_events_newest_last(self):
        term, shown, _ = opened(self)
        seen(shown, NIGHT)
        lines = frame(term)
        recent = lines[lines.index("recent") + 1 :][:3]
        self.assertIn("#3 started", recent[0])
        self.assertIn("#3 tests written, 2 commits", recent[1])
        self.assertIn("#3 code agent done", recent[2])

    def test_a_ticket_not_started_says_why(self):
        term, shown, _ = opened(self)
        seen(shown, [*OPENED, *queued(1, 2), ev(1, "not started", why="blocked by #9")])
        self.assertTrue(line_of(term, "- #1").endswith("not started: blocked by #9"))
        self.assertIn("checking #2 can start", text(term))

    def test_once_the_tickets_ended_now_shows_the_nights_end(self):
        term, shown, _ = opened(self)
        found = ev("night", "night review agent done", 600, findings=["a", "b"], cost=0.2)
        merged = [ev(1, "started", 0), ev(1, "merged", 480, pr="https://github.com/o/app/pull/7")]
        seen(shown, [*OPENED, *queued(1), *merged, found])
        lines = frame(term)
        now = lines[lines.index("now") + 1 :][:3]
        self.assertEqual(now[0].strip(), "the night's end")
        self.assertRegex(now[1], r"✓ night review → . fix → night PR → CI")
        self.assertIn("the night fix agent fixes 2 findings", now[2])

    def test_the_night_fixs_own_review_and_ci_are_still_the_fix(self):
        term, shown, _ = opened(self)
        found = ev("night", "night review agent done", 600, findings=["a"], cost=0.2)
        landing = [
            ev("night", "night fix agent done", 700, left=[], cost=0.2),
            ev(
                "night",
                "reviewed",
                800,
                status="done",
                found=0,
                head="abc1234",
                findings=[],
                cost=0.1,
            ),
            ev("night", "pushed", 810, branch="review-fix/x", head="abc1234"),
        ]
        merged = [ev(1, "started", 0), ev(1, "merged", 480, pr="https://github.com/o/app/pull/7")]
        seen(shown, [*OPENED, *queued(1), *merged, found, *landing])
        self.assertRegex(text(term), r"✓ night review → . fix → night PR → CI")
        self.assertIn("landing the night fix", text(term))

    def test_a_wait_of_the_one_failure_rule_says_so(self):
        term, shown, _ = opened(self)
        wait = ev("night", "waiting", 950, seconds=60, words="HTTP 502: Bad Gateway")
        seen(shown, [*NIGHT, wait])
        self.assertIn("waiting 60s, then trying again: HTTP 502: Bad Gateway", text(term))


class SameAsTheReport(unittest.TestCase):
    """The screen and the report, given the same events, say the same of each ticket."""

    def said(self, evs, n):
        """Ticket `n`'s line in the report, and its line on the screen, at T0 + 3000."""
        line = next(x for x in report.text(evs).split("\n") if x.startswith(f"- #{n} "))
        shown = [ANSI.sub("", x).strip() for x in frames.lines(evs, T0 + 3000, T0, (80, 40))]
        return line, next(x for x in shown if x[2:].startswith(f"#{n} "))

    def test_a_queued_ticket_waits_while_the_night_goes_on(self):
        evs = [*OPENED, *queued(1, 2), ev(1, "started")]
        line, shown = self.said(evs, 2)
        self.assertEqual(line, "- #2 t2 title: waiting")
        self.assertEqual(frames.Night(evs).state(2), "waiting")
        self.assertTrue(shown.startswith("· #2"), shown)

    def test_a_queued_ticket_is_not_started_once_the_night_ended(self):
        evs = [*OPENED, *queued(1, 2), ev(1, "started"), ev(1, "stopped", words="no spec")]
        evs += [ev("night", "stopped", words="no spec"), ev("night", "ended")]
        line, shown = self.said(evs, 2)
        self.assertEqual(line, "- #2 t2 title: not started: the night stopped")
        self.assertEqual(frames.Night(evs).state(2), "not started")
        self.assertTrue(shown.endswith("not started: the night stopped"), shown)
        summary = ANSI.sub("", "\n".join(frames.summary(evs, T0 + 3000, T0, 80)))
        self.assertIn("- 1 not started", summary)
        self.assertNotIn("waiting", summary)

    def test_a_ticket_started_again_shows_nothing_of_its_try_before(self):
        evs = [
            *OPENED,
            *queued(1),
            ev(1, "started"),
            ev(1, "code agent done", 100, words="built", cost=0.1),
        ]
        evs += [
            ev(
                1, "reviewed", 200, status="done", found=1, head="abc1234", findings=["a"], cost=0.1
            ),
            ev(1, "review fix done", 300, findings=["a"], left=[], cost=0.1),
        ]
        evs += [ev(1, "PR opened", 400, pr="https://github.com/o/app/pull/5")]
        evs += [ev("night", "resumed", 2000), ev(1, "started", 2000)]
        shown = [ANSI.sub("", x) for x in frames.lines(evs, T0 + 2090, T0, (80, 30))]
        now = shown[shown.index("now") + 1 :][:2]
        self.assertTrue(now[0].endswith("1m 30s"), now[0])
        self.assertNotIn("PR #5", now[0])
        self.assertNotIn("✓ fix", now[1])


class Moving(unittest.TestCase):
    def test_the_spinner_and_the_running_tickets_time_move_between_events(self):
        term, shown, clock = opened(self)
        seen(shown, NIGHT)
        clock.at += 1000
        shown.draw()
        before = frame(term)
        clock.at += 1.3
        shown.draw()
        after = frame(term)
        mine = lambda lines: [x for x in lines if "#3 t3 title" in x]  # noqa: E731
        self.assertNotEqual(mine(before)[0].strip()[0], mine(after)[0].strip()[0])
        self.assertTrue(mine(before)[1].endswith("5m 00s"), mine(before)[1])
        self.assertTrue(mine(after)[1].endswith("5m 01s"), mine(after)[1])

    def test_a_thread_redraws_it_until_it_closes(self):
        term, clock = FakeTerminal(), FakeClock(T0)
        shown = screen.Screen(term, term.size, clock.now, every=0.01)
        shown.open()
        self.addCleanup(shown.close)
        drawn = term.getvalue().count(HOME)
        for _ in range(200):
            if term.getvalue().count(HOME) > drawn + 2:
                break
            threading.Event().wait(0.01)
        shown.close()
        self.assertFalse(shown.thread.is_alive())
        after = term.getvalue().count(HOME)
        threading.Event().wait(0.05)
        self.assertGreater(after, drawn + 2)
        self.assertEqual(term.getvalue().count(HOME), after)


class Folding(unittest.TestCase):
    def test_more_tickets_than_rows_fold_the_waiting_ones_into_one_line(self):
        term, shown, _ = opened(self, rows=24)
        seen(shown, [*OPENED, *queued(*range(1, 14)), ev(1, "started", 0)])
        lines = frame(term)
        self.assertLessEqual(len([x for x in lines if x.strip()]), 24)
        fold = [x for x in lines if "more waiting" in x]
        self.assertEqual(len(fold), 1, text(term))
        self.assertRegex(fold[0].strip(), r"^· #\d+\u201313 \d+ more waiting$")
        self.assertIn("#1 t1 title", text(term))
        self.assertTrue(lines[-1].startswith("ctrl+c stop"), text(term))

    def test_ended_tickets_fold_too_when_waiting_ones_are_not_enough(self):
        term, shown, _ = opened(self, rows=20)
        done = [e for n in range(1, 11) for e in (ev(n, "started"), ev(n, "merged", 60, pr="u/1"))]
        seen(shown, [*OPENED, *queued(*range(1, 14)), *done, ev(11, "started", 70)])
        lines = frame(term)
        self.assertLessEqual(len(lines), 20)
        self.assertEqual(len([x for x in lines if "earlier ended" in x]), 1, text(term))
        self.assertIn("#11 t11 title", text(term))
        self.assertTrue(lines[-1].startswith("ctrl+c stop"), text(term))


class Closing(unittest.TestCase):
    def test_close_gives_the_terminal_back_and_leaves_a_summary(self):
        term, shown, clock = opened(self)
        seen(shown, [*NIGHT, ev("night", "stopped", 950, words="Ctrl+C")])
        shown.say("report: /nights/x/report.md")
        clock.at += 960
        shown.close()
        out = term.getvalue()
        back = out.rindex("\x1b[?1049l")
        self.assertIn("\x1b[?25h", out[back - 6 :])
        left = ANSI.sub("", out[back:]).strip().split("\n")
        self.assertIn("the night stopped: Ctrl+C", left[0])
        self.assertTrue(left[0].endswith("16m · $1.04"), left[0])
        self.assertIn("✓ 1 merged", left[1])
        self.assertTrue(any(x.strip().startswith("\u00d7 #2") for x in left), left)
        self.assertEqual(left[-1], "report: /nights/x/report.md")

    def test_close_twice_gives_it_back_once(self):
        term, shown, _ = opened(self)
        shown.close()
        shown.close()
        self.assertEqual(term.getvalue().count("\x1b[?1049l"), 1)

    def test_with_no_event_seen_only_the_lines_said_stay(self):
        term, shown, _ = opened(self)
        shown.say("night-flow can't start the night: gh isn't signed in")
        shown.close()
        left = ANSI.sub("", term.getvalue().split("\x1b[?1049l")[-1]).strip()
        self.assertEqual(left, "night-flow can't start the night: gh isn't signed in")


class Wanted(unittest.TestCase):
    def test_only_a_big_enough_terminal_outside_ci_gets_the_screen(self):
        term, plain = FakeTerminal(), io.StringIO()
        big, small = (lambda: (80, 30)), (lambda: (59, 30))
        self.assertTrue(screen.wanted(term, {"TERM": "xterm"}, big))
        self.assertFalse(screen.wanted(plain, {"TERM": "xterm"}, big))
        self.assertFalse(screen.wanted(term, {"TERM": "dumb"}, big))
        self.assertFalse(screen.wanted(term, {"TERM": "xterm", "CI": "true"}, big))
        self.assertFalse(screen.wanted(term, {"TERM": "xterm"}, small))
        self.assertFalse(screen.wanted(term, {"TERM": "xterm"}, lambda: (80, 19)))


def left_on(term):
    """What stays on `term` once the screen gave it back, as plain lines."""
    return ANSI.sub("", term.getvalue().split("\x1b[?1049l")[-1]).strip().split("\n")


class WholeNight(unittest.TestCase):
    def test_a_night_on_the_screen_prints_no_plain_lines_and_leaves_its_summary(self):
        term, shown, _ = opened(self)
        run = night_v2(self, tickets=(1, 2), shown=shown)
        self.assertEqual(run.code, 0)
        self.assertEqual(run.lines, [])
        self.assertIn("✓ 2 merged", text(term))
        shown.close()
        left = left_on(term)
        self.assertIn("night-flow  o/app  the night ended", left[0])
        self.assertIn("✓ 2 merged", left[1])
        self.assertTrue(left[-1].startswith("report: ") and left[-1].endswith("report.md"))

    def test_a_resumed_night_counts_the_events_from_before_its_cut(self):
        _, top, world = world_of(self, (1, 2))
        fake = FakeOutside(world)
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        gate = outside.Outside(
            cut_when(fake, agent("tests", 2)), now=fake.clock.now, sleep=fake.clock.sleep
        )
        night.start(gate, top, ("2026-12-21", home), say=lambda line: None)
        term, shown, _ = opened(self)
        drawn = []
        resumed = night.Events.log

        def first_frame(events, ticket, event, **facts):
            if event == "resumed":
                drawn.append(text(term))
            resumed(events, ticket, event, **facts)

        with mock.patch.object(night.Events, "log", first_frame):
            gate = outside.Outside(fake, now=fake.clock.now, sleep=fake.clock.sleep)
            night.start(gate, top, ("2026-12-21", home), shown.say, True, shown.see)
        self.assertIn("1 of 2 done", drawn[0])
        self.assertIn("✓ #1 Ticket 1", drawn[0])
        self.assertIn("✓ 2 merged", text(term))

    def test_a_ticket_that_replaces_its_old_pr_is_shown(self):
        _, top, world = world_of(self, (1,))
        fake = FakeOutside(world)
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        cut = cut_when(fake, lambda cmd: cmd[:3] == ["gh", "pr", "view"])
        term, shown, _ = opened(self)
        for run, resume in ((cut, False), (fake, True)):
            gate = outside.Outside(run, now=fake.clock.now, sleep=fake.clock.sleep)
            where = ("2026-12-21", home)
            see = shown.see if resume else None
            code = night.start(gate, top, where, lambda line: None, resume, see)
        self.assertEqual(code, 0)
        self.assertIn("✓ 1 merged", text(term))


class FromTheCommandLine(unittest.TestCase):
    def setUp(self):
        self.term = FakeTerminal()
        env = {"TERM": "xterm", "COLUMNS": "80", "LINES": "30"}
        patches = [
            mock.patch.dict(os.environ, env),
            mock.patch("sys.stdout", self.term),
            mock.patch.object(cli, "keep_awake"),
            mock.patch.object(cli, "hang_up_as_ctrl_c"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("CI", None)
        _, _, self.top = cloned(self, {"README.md": "# app\n"})
        no_gh(self)

    def run_start(self, first_call):
        """`night-flow start` whose first outside call is `first_call(cmd)`."""
        calls = []

        def run(cmd, **how):
            calls.append(cmd)
            if len(calls) == 1:
                return first_call(cmd)
            raise AssertionError("one call only")

        return cli.command(["night-flow", "start"], outside.Outside(run), Path("/no"))

    def test_the_screen_shows_before_the_first_outside_call_returns(self):
        drawn = []

        def first(cmd):
            drawn.append(text(self.term))
            return 1, "", "fatal: not a git repository"

        with mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(self.run_start(first), 1)
        self.assertTrue(drawn[0].startswith("night-flow"), drawn)
        self.assertTrue(any(c in drawn[0] for c in screen.frame.SPINNER), drawn)
        self.assertIn("\x1b[?25h\x1b[?1049l", self.term.getvalue())
        self.assertIn("not a git repository", err.getvalue())

    def test_ctrl_c_gives_the_terminal_back(self):
        def first(cmd):
            raise KeyboardInterrupt

        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(self.run_start(first), night.INTERRUPTED)
        self.assertTrue(self.term.getvalue().endswith("\x1b[?25h\x1b[?1049l"))

    def test_the_night_gets_the_screens_lines_and_events(self):
        with mock.patch.object(night, "start", return_value=0) as start:
            self.assertEqual(cli.main(["night-flow", "start"]), 0)
        say, resume, see = start.call_args.args[3:]
        self.assertEqual((say.__name__, resume, see.__name__), ("say", False, "see"))

    def test_not_a_terminal_the_night_prints_its_plain_lines(self):
        with mock.patch("sys.stdout", io.StringIO()), mock.patch.object(night, "start") as start:
            start.return_value = 0
            cli.main(["night-flow", "start"])
        say, _, see = start.call_args.args[3:]
        self.assertIs(say, print)
        self.assertIsNone(see)


if __name__ == "__main__":
    unittest.main()
