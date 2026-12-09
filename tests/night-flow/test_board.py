"""The live board: its rows, its states and notes, and what it reads from the night."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import PR, fake_board, fix_night, nf, queue_night


class Board(unittest.TestCase):
    """#83: the live view as a board, rendered from a fake night with colours off."""

    def test_a_header_then_running_then_waiting_then_done_each_with_its_mark(self):
        rows = nf.board_rows(fake_board(), 720.0, nf.Style(), 100)
        self.assertEqual(
            rows,
            [
                "night-flow · o/app · night 2026-12-06 · cap 2 · claude-opus-5-5",
                "███▓▓▓▒▒▒▒▒▒▒░░░░░░░  1/6 merged · 2 running · 1 waiting · 1 stopped"
                " · 43m 00s · $4.10",
                "",
                "▶ #14 Search  sonnet · tests-off · 10m 20s · $1.20",
                "    ✓ setup                        41s",
                "    ✓ test agent                   3m 40s",
                "    ⠋ code agent                   1m 05s",
                f"▶ #17 Export  {PR}41 · 12m 00s",
                "    ⠋ merging                      30s",
                "",
                "◷ #15 Dark mode  waiting for a lane (lane:ui)  7m 00s",
                "· #16 Weekly goals",
                "",
                f"✓ #11 {PR}31  Login page  14m 00s · $2.10",
                "✗ #12 Fix totals  9m 00s · $0.80",
                "    agent says question: Which?",
                "    the next night redoes it from the start",
            ],
        )

    def test_the_night_review_and_a_night_stop_show_under_the_header(self):
        b = fake_board(
            others=(("night", nf.Doing("night review agent running", 690.0)),),
            stops=("new issue(s) created during the night: #20",),
        )
        rows = nf.board_rows(b, 720.0, nf.Style(), 100)
        self.assertEqual(
            rows[2:4],
            [
                "⠋ night  review agent running  30s",
                "✗ night stopped: new issue(s) created during the night: #20",
            ],
        )

    def test_the_spinner_turns_with_each_redraw(self):
        frames = {
            nf.board_rows(fake_board(), 720.0 + i * nf.VIEW_EVERY, nf.Style(), 100)[6][4]
            for i in range(len(nf.SPIN))
        }
        self.assertEqual(frames, set(nf.SPIN))

    def test_issue_and_pr_numbers_are_links_where_the_terminal_shows_them(self):
        rows = nf.board_rows(fake_board(), 720.0, nf.Style(links=True), 200)
        issue = "\x1b]8;;https://github.com/o/app/issues/11\x1b\\#11\x1b]8;;\x1b\\"
        # a done ticket's PR is its full URL as text, not a link, wherever the board runs
        self.assertEqual(rows[13], f"✓ {issue} {PR}31  Login page  14m 00s · $2.10")

    def test_a_done_tickets_pr_is_its_full_url_in_terminal_app_and_unknown_terminals(self):
        for env in ({"TERM_PROGRAM": "Apple_Terminal"}, {"TERM_PROGRAM": "SomethingNew"}, {}):
            rows = nf.board_rows(fake_board(), 720.0, nf.term_style(env), 100)
            merged = next(r for r in rows if "Login page" in r)
            self.assertIn(f"{PR}31", nf.visible(merged), env)
            self.assertNotIn("\x1b]8", merged, env)  # plain text: ⌘-click opens it
        # a narrow terminal cuts the title, not the URL
        rows = nf.board_rows(fake_board(), 720.0, nf.Style(), len(f"✓ #11 {PR}31  Lo"))
        self.assertIn(f"{PR}31", next(r for r in rows if r.startswith("✓ #11")))

    def test_a_stopped_tickets_pr_is_its_full_url(self):
        b = fake_board()
        t = nf.BoardTicket(12, "Sum", "stopped", reason="CI red", pr=PR + "33")
        rows = nf.board_rows(b._replace(tickets=(t,)), 720.0, nf.term_style({}), 100)
        self.assertIn(f"✗ #12 {PR}33  Sum", [nf.visible(r) for r in rows])

    def test_the_header_shows_the_settings_that_are_not_defaults(self):
        b = fake_board()._replace(settings="model m (per-repo) · requiredChecks check (ruleset)")
        rows = nf.board_rows(b, 720.0, nf.Style(), 100)
        self.assertEqual(rows[1], "model m (per-repo) · requiredChecks check (ruleset)")
        self.assertTrue(rows[2].startswith("███"))
        cfg = {**nf.DEFAULTS, "model": "m", "requiredChecks": ["check", "e2e"], "setup": "npm ci"}
        sources = {
            **dict.fromkeys(nf.DEFAULTS, "default"),
            "model": "per-repo",
            "requiredChecks": "ruleset",
            "setup": "package-lock.json",
        }
        self.assertEqual(
            nf.settings_short(cfg, sources),
            "model m (per-repo) · requiredChecks check, e2e (ruleset) · setup npm ci "
            "(package-lock.json)",
        )
        self.assertEqual(nf.settings_short(nf.DEFAULTS, dict.fromkeys(nf.DEFAULTS, "default")), "")

    def test_colours_mark_merged_green_stopped_red_waiting_yellow_queued_dim(self):
        rows = nf.board_rows(fake_board(), 720.0, nf.Style(color=True), 100)
        self.assertTrue(rows[13].startswith("\x1b[32;1m✓\x1b[0m #11"))
        self.assertTrue(rows[14].startswith("\x1b[31;1m✗\x1b[0m #12"))
        self.assertTrue(rows[10].startswith("\x1b[33m◷\x1b[0m #15"))
        self.assertEqual(rows[11], "\x1b[2m· #16 Weekly goals\x1b[0m")

    def test_no_color_and_link_support_come_from_the_environment(self):
        style = nf.term_style
        self.assertEqual((style({}).color, style({"NO_COLOR": "1"}).color), (True, False))
        self.assertFalse(style({"TERM_PROGRAM": "Apple_Terminal"}).links)  # URLs as text
        for env in (
            {"TERM_PROGRAM": "iTerm.app"},
            {"KITTY_WINDOW_ID": "1"},
            {"VTE_VERSION": "7200"},
            {"NIGHT_FLOW_LINKS": "1"},
        ):
            self.assertTrue(style(env).links, env)
        self.assertFalse(style({"TERM_PROGRAM": "iTerm.app", "NIGHT_FLOW_LINKS": "0"}).links)

    def test_a_long_row_is_cut_to_the_width_and_its_colour_and_link_closed(self):
        st = nf.Style(color=True, links=True)
        row = st.link(st("#1 " + "x" * 40, "bold"), "https://x/1")
        cut = nf.fit(row, 10)
        self.assertEqual(nf.visible(cut), "#1 xxxxxx…")
        self.assertTrue(cut.endswith("\x1b]8;;\x1b\\\x1b[0m"))
        self.assertEqual(nf.fit("short", 10), "short")

    def test_on_a_short_terminal_the_steps_go_first_then_rows_are_counted(self):
        st, b = nf.Style(), fake_board()
        rows = nf.board_rows(b, 720.0, st, 100, height=15)
        self.assertEqual(len(rows), 15)  # 17 with the finished steps
        self.assertNotIn("    ✓ setup                        41s", rows)
        rows = nf.board_rows(b, 720.0, st, 100, height=8)
        self.assertEqual((len(rows), rows[-1]), (8, "… and 8 more rows"))

    def test_the_end_of_the_night_box(self):
        b = fake_board(stops=("deadline",))._replace(
            tickets=tuple(t for t in fake_board().tickets if t.state in ("merged", "stopped"))
        )
        self.assertEqual(
            nf.summary_box(b, "/state/2026-12-06/report.md", nf.Style(), 100),
            [
                "╭─ night 2026-12-06 ─────────────────────╮",
                "│ ✓ 1 merged   ✗ 1 stopped   4 not done  │",
                "│ 43m 00s · $4.10                        │",
                "│ ✓ #11 https://github.com/o/app/pull/31 │",
                "│ ✗ #12 agent says question: Which?      │",
                "│ night stopped: deadline                │",
                "│ report: /state/2026-12-06/report.md    │",
                "╰────────────────────────────────────────╯",
            ],
        )

    def test_the_view_keeps_each_tickets_steps_times_costs_and_states(self):
        t = [0.0]
        with mock.patch.object(nf.process, "clock", lambda: t[0]):
            n = queue_night([1, 2, 3, 4, 5, 6])  # its view starts at t 0
            n.view.style = nf.Style()
            n.opener.snap = {
                "tickets": [1, 2, 3, 4, 5, 6],
                "titles": {str(i): f"t{i}" for i in range(1, 7)},
            }
            n.tickets.data.update(
                {
                    "1": {"status": "merged", "title": "One", "pr": PR + "9"},
                    "2": {"status": "stopped", "reason": "red CI"},
                    "6": {"status": "running"},
                }
            )
            n.queue.running[3] = "default"
            n.agent_runs.launch.agents = {7: nf.Agent(3, "build", 50.0, None)}
            n.view.queue({4: "waiting for a free slot"})
            with n.view.owner(3):
                n.view.doing("running setup")
                t[0] = 40.0
                n.view.doing("test agent running")
                n.view.spend(3, 1.5)
                n.view.spend(3, "n/a")
                t[0] = 100.0
                b = n.board.board()
        states = {x.n: x.state for x in b.tickets}
        self.assertEqual(
            states,
            {1: "merged", 2: "stopped", 3: "running", 4: "waiting", 5: "queued", 6: "unfinished"},
        )
        three = b.tickets[2]
        self.assertEqual(
            (three.doing, three.done, three.cost, three.started),
            (nf.Doing("code agent running", 50.0), (("running setup", 40.0),), 1.5, 0.0),
        )
        self.assertEqual((b.tickets[0].title, b.cost, b.took, b.total), ("One", 1.5, 100.0, 6))

    def test_a_running_agent_shows_the_command_it_started(self):
        # #425: "code agent 8m" alone hid an 8-minute browser check
        now = Path(tempfile.mkdtemp()) / "now"
        now.write_text("npx playwright test --project=chromium")
        with mock.patch.object(nf.process, "clock", lambda: 100.0):
            n = queue_night([3])
            n.opener.snap = {"tickets": [3], "titles": {"3": "Search"}}
            n.queue.running[3] = "default"
            n.agent_runs.launch.agents = {
                7: nf.Agent(3, "build", 50.0, None, now),
                8: nf.Agent("night", "night-review", 90.0, None, now),
            }
            b = n.board.board()
        self.assertEqual(
            b.tickets[0].doing,
            nf.Doing("code agent running", 50.0, "npx playwright test --project=chromium"),
        )
        rows = nf.board_rows(b, 100.0, nf.Style(), 60)
        self.assertIn("    ⠋ code agent                   50s", rows)
        self.assertIn("      $ npx playwright test --project=chromium", rows)
        self.assertIn("⠋ night  review agent running  10s  $ npx playwright test -…", rows)

    def test_step_names_in_the_view(self):
        self.assertEqual(
            [
                nf.short_name(x)
                for x in (
                    "ticket review agent running",
                    "night review agent running",
                    "code agent running",
                    "test agent running",
                    "CI fix agent running (1/2: CI red (lint))",
                    "rebasing onto night/2026-12-06",
                    "waiting for CI on PR 9",
                    "pushing and opening its PR",
                    "something else",
                )
            ],
            [
                "ticket review agent",
                "night review agent",
                "code agent",
                "test agent",
                "CI fix agent 1/2: CI red (lint)",
                "rebase",
                "waiting for CI",
                "push",
                "something else",
            ],
        )

    def test_the_box_ends_the_night_on_a_terminal_only(self):
        for fancy in (True, False):
            n = queue_night([])
            n.view.style = nf.Style()
            n.view.fancy = fancy
            n.cleanup.clear_worktrees = lambda: None
            out = io.StringIO()
            with (
                contextlib.redirect_stdout(out),
                mock.patch.object(nf.end_report, "render_report", lambda state: "# report"),
            ):
                n.flow.end(review=False)
            # never the full report (#110): the box on a terminal, then where the report is
            self.assertEqual("╰" in out.getvalue(), fancy)
            self.assertNotIn("# report", out.getvalue())
            end = f"Markdown: {n.folder.report}\nNext: `/night-flow:morning`\n"
            self.assertTrue(out.getvalue().endswith(end), out.getvalue())
            self.assertEqual(n.folder.report.read_text(), "# report")


class EveryStateOnTheBoard(unittest.TestCase):
    """#103: each fact night.log holds has a readable place on the board. Colours off."""

    LONG = (
        "the implementer changed the acceptance tests: test/e2e/size.test.js (lines the test "
        "writer wrote were changed or removed), and the fix agent made no commits after it"
    )

    def board(self, tickets, width=60, **kw):
        b = fake_board()._replace(tickets=tickets, **kw)
        return nf.board_rows(b, 720.0, nf.Style(), width)

    def test_a_stop_reason_is_wrapped_never_cut_and_says_whats_next(self):
        rows = self.board((nf.BoardTicket(12, "Size", "stopped", reason=self.LONG),), width=80)
        block = rows[rows.index("✗ #12 Size") + 1 :]
        self.assertEqual(" ".join(x.strip() for x in block[:3]), self.LONG)
        self.assertTrue(all(len(x) <= 80 for x in block))
        self.assertEqual(block[3], "    the next night redoes it from the start")

    def test_a_reason_longer_than_three_lines_points_to_the_report(self):
        rows = self.board((nf.BoardTicket(12, "Size", "stopped", reason="gate output " * 40),))
        self.assertTrue(rows[-2].endswith("… (full reason in report.md)"), rows)
        self.assertEqual(len(rows) - rows.index("✗ #12 Size"), 5)

    def test_a_ticket_behind_a_stop_says_it_wont_run_tonight(self):
        results = {"12": {"status": "stopped"}, "13": {"status": "running"}}
        self.assertEqual(nf.wont_run("blocked by #12", results), "won't run tonight: #12 stopped")
        self.assertEqual(nf.wont_run("blocked by #13", results), "blocked by #13")
        self.assertEqual(
            nf.wont_run("assigned to someone", results), "won't run tonight: assigned to someone"
        )
        self.assertIsNone(nf.wont_run(None, results))
        t = nf.BoardTicket(16, "Goals", "queued", why="won't run tonight: #12 stopped")
        self.assertIn("⊘ #16 Goals  won't run tonight: #12 stopped", self.board((t,)))

    def test_waits_fix_tries_and_notes_under_a_running_ticket(self):
        step = nf.Doing("CI fix agent running (1/2: CI red (e2e))", 700.0)
        notes = (
            ("ticket review: 3 findings, one fix try; worst: sum.js:3 off by one", False),
            ("CI red (e2e), fix try 1/2", False),
            ("merge refused: Required approving review", True),
        )
        t = nf.BoardTicket(14, "Search", "running", started=0.0, doing=step, notes=notes)
        rows = self.board((t,))
        self.assertIn("    ⠋ CI fix agent 1/2: CI red (e2e) 20s", rows)
        self.assertEqual(
            rows[-2:],
            ["    · CI red (e2e), fix try 1/2", "    ! merge refused: Required approving review"],
        )
        for text in (
            "usage limit, retrying at 05:00",
            "GitHub rate limit, retrying at 04:10",
        ):
            t = nf.BoardTicket(14, "Search", "running", started=0.0, doing=nf.Doing(text, 700.0))
            self.assertIn(text, "\n".join(self.board((t,))))

    def test_a_merged_ticket_keeps_its_warnings(self):
        t = nf.BoardTicket(
            11,
            "Fps",
            "merged",
            pr=PR + "31",
            notes=(("PR 31 CI red, re-running once", False), ("WARNING: throttled: CPU 70%", True)),
        )
        rows = self.board((t,))
        self.assertEqual(rows[-1], "    ! WARNING: throttled: CPU 70%")
        self.assertNotIn("re-running once", "\n".join(rows))

    def test_night_warnings_under_the_header(self):
        n = fix_night(results={"_night": {}})
        n.opener.snap = {"tickets": [], "titles": {}}
        n.say.warn("WARNING: ANTHROPIC_API_KEY is set; claude -p will bill the API")
        n.say.warn("continuing the night of 2026-12-06 (2/5 merged)")
        rows = nf.board_rows(n.board.board(), 0.0, nf.Style(), 100)
        self.assertEqual(
            rows[2:4],
            [
                "! ANTHROPIC_API_KEY is set; claude -p will bill the API",
                "! continuing the night of 2026-12-06 (2/5 merged)",
            ],
        )

    def test_a_note_goes_to_the_ticket_its_thread_works_on(self):
        n = fix_night()
        n.opener.snap = {"tickets": [3], "titles": {"3": "t3"}}
        with n.view.owner(3):
            n.say.note("#3 CI red (lint), fix try 1/2")
            n.view.doing("running setup")
            n.queue.running[3] = "default"
            board = n.board.board()
        self.assertEqual(board.tickets[0].notes, (("CI red (lint), fix try 1/2", False),))

    def test_a_long_night_stop_wraps_under_the_header(self):
        rows = self.board(
            (),
            stops=(
                "new issue(s) created during the night, review them first: "
                + ", ".join(f"#{i}" for i in range(100, 130)),
            ),
        )
        stop = [r for r in rows if r.startswith(("✗ night", "  #"))]
        self.assertGreater(len(stop), 1)
        self.assertTrue(all(len(r) <= 60 for r in stop))


if __name__ == "__main__":
    unittest.main()
