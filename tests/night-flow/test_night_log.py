"""night.log: its writers, and its readers as the report reads it, for this night-flow's lines
and past nights'."""

import html
import unittest

from fakes import nf, night_state


def written(write):
    """The night.log lines `write(log)` writes through a NightLog, as plain text."""
    lines = []
    write(nf.NightLog(lambda msg, kind=None: lines.append(f"[{kind}] {msg}" if kind else msg)))
    return lines


class LogLines(unittest.TestCase):
    """The machine-read lines keep the exact text past nights' logs have, so they still read."""

    def test_each_writer_writes_the_line_past_nights_have(self):
        def write(log):
            log.started(3, "Add a button", "solo")
            log.started(5, "Fix a typo", "")  # no lane label, not solo: no tag
            log.run_started(3, "build")
            log.run_cost(3, "build", 1.234)
            log.merged(3)
            log.stopped(4, nf.Reason(nf.StopKind.CI, "CI still red"))
            log.night_stopped(nf.Reason(nf.StopKind.USAGE, "usage limit"))
            log.reviewing("night/2026-12-06", 2)
            log.fixing(3, "review-fix/x")
            log.fix_merged()
            log.note("anything at all", kind="github")

        self.assertEqual(
            written(write),
            [
                "start #3 Add a button [solo]",
                "start #5 Fix a typo",
                "#3 build run started",
                "#3 build run: $1.23",
                "#3 merged",
                "[ci] TICKET STOPPED: #4 CI still red",
                "[usage] NIGHT STOPPED: usage limit",
                "reviewing night/2026-12-06 (2 merged tickets)",
                "fixing 3 review findings on review-fix/x",
                "review fix merged",
                "[github] anything at all",
            ],
        )


class ReadBack(unittest.TestCase):
    """What the writers write, the readers read back as events: the report's times, labels and
    stops."""

    def night(self):
        def log(at):
            at("22:00:00").started(1, "a", "lane:ui, solo")
            at("22:00:01").run_started(1, "build")
            at("22:05:01").run_cost(1, "build", 0.5)
            at("22:05:02").note(nf.doing_line(1, f"{nf.WAITING_FOR_CI} 7", 0))
            at("22:09:00").merged(1)
            at("22:10:00").started(2, "b", "")
            at("22:12:00").stopped(2, nf.Reason(nf.StopKind.CI, "CI still red\nafter 2 tries"))
            at("22:13:00").night_stopped(nf.Reason(nf.StopKind.USAGE, "usage limit"))

        return nf.read_log(nf.NightFolder(night_state({}, log=log)).log)

    def test_each_line_reads_as_its_event(self):
        events = [nf.event(line.msg) for line in self.night()]
        self.assertEqual(
            [e for e in events if e],
            [
                nf.StartLine("1", "lane:ui, solo"),
                nf.MergedLine("1"),
                nf.StartLine("2", None),
                nf.StopLine("2", "CI still red\nafter 2 tries"),
                nf.NightStopLine("usage limit"),
            ],
        )
        self.assertIsNone(nf.event("anything at all"))

    def test_the_report_reads_spans_labels_stops_and_the_timeline(self):
        log = self.night()
        self.assertEqual(nf.spans(log), {"1": 540, "2": 120})
        self.assertEqual(nf.labels_of(log), {"1": "lane:ui, solo"})
        self.assertEqual(nf.stop_line(log, ticket="2").time, "22:12:00")
        self.assertEqual(nf.stop_line(log, night="usage").time, "22:13:00")
        self.assertIsNone(nf.stop_line(log, ticket="1"))
        self.assertEqual([line.kind for line in log if nf.is_stop(line.msg)], ["ci", "usage"])
        self.assertEqual(
            nf.timeline(log)["1"],
            [nf.Piece("build", 79201, 79501, 0.5), nf.Piece("CI", 79502, 79740, None)],
        )

    def test_brackets_in_a_title_are_not_its_labels(self):
        """#484 L2: only a lane and solo are labels; a title's own brackets are its title."""
        lines = written(
            lambda log: (
                log.started(1, "Fix the [api] bug", ""),
                log.started(2, "Fix the bug [api]", ""),
                log.started(3, "Fix the bug [api]", "lane:ui"),
                log.started(4, "Allow [x, y]", "solo"),
            )
        )
        self.assertEqual(
            [nf.event(x) for x in lines],
            [
                nf.StartLine("1", None),
                nf.StartLine("2", None),
                nf.StartLine("3", "lane:ui"),
                nf.StartLine("4", "solo"),
            ],
        )

    def test_a_ticket_run_again_is_timed_from_its_last_start(self):
        def log(at):
            at("22:00:00").started(2, "b", "")
            at("22:10:00").started(2, "b", "")
            at("22:15:00").merged(2)

        self.assertEqual(
            nf.spans(nf.read_log(nf.NightFolder(night_state({}, log=log)).log)), {"2": 300}
        )


class PastNights(unittest.TestCase):
    """A night.log an older night-flow wrote, by hand here, still reads."""

    def test_a_night_without_kinds_renders_with_its_stops_under_stop(self):
        """#200: a night from before kinds (0.4.18): what it stopped on files under the
        catch-all "stop", and its untagged log lines are no gap."""
        state = night_state(
            {
                "_night": {"pid": 0, "stops": ["usage limit, reset time unknown"]},
                "1": {"title": "a", "status": "stopped", "reason": "CI still red after 2 tries"},
                "2": {"title": "b", "status": "merged", "pr": "https://github.com/o/r/pull/2"},
            },
            snapshot={"tickets": [1, 2]},
        )
        (state / "night.log").write_text(
            "22:00:00 #1 CI red (test), fix try 1/2\n"
            "22:01:00 TICKET STOPPED: #1 CI still red after 2 tries\n"
            "22:02:00 NIGHT STOPPED: usage limit, reset time unknown\n"
        )
        found = nf.gaps(nf.read_night(state))
        self.assertEqual(list(found), ["stop"])
        self.assertEqual(len(found["stop"]), 2)  # the night's stop and #1's; no log line
        self.assertIn("CI still red after 2 tries", nf.render_report(state))
        page = nf.render_html(state)
        self.assertIn("<h2>Gaps</h2>", page)
        self.assertIn(html.escape(nf.GAPS["stop"].what), page)

    def test_a_run_from_before_its_start_line_is_timed_from_the_line_before(self):
        """A night from before 0.4.33 has no `run started` line."""
        log = [nf.Line(0, "", "start #3 a"), nf.Line(30, "", "#3 build run: $1.00")]
        self.assertEqual(nf.timeline(log), {"3": [nf.Piece("build", 0, 30, 1.0)]})

    def test_lines_without_a_time_belong_to_the_line_before_and_midnight_goes_on(self):
        state = night_state({})
        (state / "night.log").write_text(
            "23:59:00 [github] gh failed (connection reset\nby peer)\n00:01:00 #1 merged\n"
        )
        log = nf.read_log(nf.NightFolder(state).log)
        self.assertEqual([(x.at, x.kind) for x in log], [(86340, "github"), (86460, None)])
        self.assertEqual(log[0].msg, "gh failed (connection reset\nby peer)")


if __name__ == "__main__":
    unittest.main()
