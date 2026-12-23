"""Tests for `bench/smoke.py check`: from a night's events and GitHub (faked), which of the
smoke's paths ran. No network. Run: python3 -m unittest discover -s bench"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup  # noqa: E402
import smoke  # noqa: E402

REPO = "me/nf-smoke"
PR = f"https://github.com/{REPO}/pull/"
REFUSAL = f"X Pull request {REPO}#7 is not mergeable: the base branch policy prohibits the merge."
RED_TICKET = [
    (2, "started", {}),
    (2, "PR opened", {"pr": f"{PR}6"}),
    (2, "CI re-run", {"checks": "changes"}),
    (2, "CI red", {"checks": "changes", "head": "1a2b3c4"}),
    (2, "CI fix agent done", {}),
    (2, "reviewed", {}),
    (2, "pushed", {}),
    (2, "rebased", {"onto": "abc1234", "conflicts": ["CHANGES.md"]}),
    (2, "rebase agent done", {}),
    (2, "reviewed", {}),
    (2, "pushed", {}),
    (2, "CI green", {}),
    (2, "merged", {"pr": f"{PR}6"}),
]
CUT_TICKET = [
    (3, "started", {}),
    (3, "pushed", {}),
    (3, "PR opened", {"pr": f"{PR}7"}),
    ("night", "stopped", {"words": "Ctrl+C"}),
    ("night", "resumed", {}),
    (3, "started", {}),
    (3, "replaced", {"was": "1a2b3c4"}),
    (3, "pushed", {}),
    (3, "PR opened", {"pr": f"{PR}9"}),
    (3, "CI green", {}),
    (3, "stopped", {"words": REFUSAL}),
]
WAITING_TICKET = [
    (6, "started", {}),
    (6, "pushed", {}),
    (6, "PR opened", {"pr": f"{PR}10"}),
    (6, "CI green", {}),
    (6, "merged", {"pr": f"{PR}10"}),
]
REST = [
    (4, "started", {}),
    (4, "stopped", {"words": "(a) or (b)?"}),
    (5, "not started", {"why": "blocked by #3"}),
    *WAITING_TICKET,
    ("night", "night PR opened", {"pr": f"{PR}8"}),
    ("night", "ended", {}),
]
FIRST = [
    ("night", "opened", {"branch": "night/2026-12-06"}),
    *[(n, "queued", {"title": f"T{n}"}) for n in (2, 3, 4, 5, 6)],
    *RED_TICKET,
    *CUT_TICKET,
    *REST,
]
SECOND = [
    ("night", "opened", {"branch": "night/2026-12-06-2"}),
    (5, "queued", {"title": "T5"}),
    (5, "not started", {"why": "blocked by #3"}),
    ("night", "ended", {}),
]


def without(events, ticket, *names):
    return [e for e in events if e[0] != ticket or e[1] not in names]


class FakeGitHub:
    """What GitHub shows after the two nights: setup.run for the check's reads."""

    def __init__(self):
        self.runs = [{"run_attempt": 1, "conclusion": "success"}]
        self.runs += [{"run_attempt": 2, "conclusion": "failure"}]
        self.commits = [("def5678aa", "Filter by tag"), ("abc1234ff", smoke.MOVED)]
        said = f"night-flow stopped this ticket:\n\n{REFUSAL}"
        self.waiting = [("6666666aa", "Delete"), ("2222222aa", "Filter by tag")]
        self.prs = {
            f"{PR}6": {"mergeCommit": {"oid": "2222222aa"}},
            f"{PR}10": {"headRefOid": "6666666aa"},
            f"{PR}7": {"state": "CLOSED", "comments": []},
            f"{PR}9": {"state": "OPEN", "comments": [{"body": said}]},
            f"{PR}8": {"state": "OPEN", "createdAt": "2026-12-06T01:00:00Z", "closedAt": None},
        }
        self.from_branch = {"ticket/3": [f"{PR}7", f"{PR}9"]}

    def __call__(self, *cmd, **_):
        if cmd[:3] == ("gh", "pr", "view"):
            fields = cmd[cmd.index("--json") + 1].split(",")
            return json.dumps({f: self.prs[cmd[3]][f] for f in fields})
        if cmd[:3] == ("gh", "pr", "list"):
            assert cmd[cmd.index("--state") + 1] == "all"
            head = cmd[cmd.index("--head") + 1]
            urls = self.from_branch.get(head, [])
            return json.dumps([{"url": u, "state": self.prs[u]["state"]} for u in urls])
        assert cmd[:2] == ("gh", "api") and len(cmd) == 3, f"a read only: {cmd}"
        if cmd[2].startswith(f"repos/{REPO}/actions/runs?branch=ticket/2&"):
            return json.dumps({"workflow_runs": self.runs})
        if cmd[2].startswith(f"repos/{REPO}/commits?sha=night/2026-12-06&"):
            return json.dumps([{"sha": s, "commit": {"message": m}} for s, m in self.commits])
        if cmd[2].startswith(f"repos/{REPO}/commits?sha=6666666aa&"):
            return json.dumps([{"sha": s, "commit": {"message": m}} for s, m in self.waiting])
        raise AssertionError(f"an unexpected read: {cmd}")


class Nights(unittest.TestCase):
    def check(self, first=FIRST, second=SECOND, github=None):
        """`smoke.py check` on nights with these events; return (exit code, its lines by path)."""
        nights = {"v2-2026-12-06": first, "v2-2026-12-06-2": second}
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            for i, (name, events) in enumerate(nights.items()):
                if events is None:
                    continue
                folder = Path(tmp) / "me-nf-smoke" / name
                folder.mkdir(parents=True)
                lines = [
                    json.dumps({"at": f"2026-12-06T0{2 * i}:00:00Z", "ticket": t, "event": e, **f})
                    for t, e, f in events
                ]
                (folder / "events.jsonl").write_text("\n".join(lines) + "\n")
            with (
                mock.patch.object(setup, "STATE", Path(tmp)),
                mock.patch.object(setup, "run", github or FakeGitHub()),
                contextlib.redirect_stdout(out),
            ):
                try:
                    smoke.main(["check", REPO])
                    code = 0
                except SystemExit as e:
                    code = e.code
        self.said = out.getvalue()
        return code, [line for line in self.said.splitlines() if line.startswith(("ran", "NOT"))]

    def assert_only_missing(self, path, why, also=(), **how):
        """The check misses `path`, for `why`, and only the paths `also` names beside it."""
        code, lines = self.check(**how)
        self.assertEqual(code, 1)
        missing = [line for line in lines if line.startswith("NOT RUN")]
        self.assertEqual(len(missing), 1 + len(also), self.said)
        self.assertIn(why, next(line for line in missing if path in line))
        for other in also:
            self.assertTrue(any(other in line for line in missing), self.said)


class Check(Nights):
    def test_a_night_that_took_every_path(self):
        code, lines = self.check()
        self.assertEqual(code, 0, self.said)
        self.assertEqual(len(lines), 6)
        self.assertTrue(all(line.startswith("ran") for line in lines))
        self.assertIn("the base branch policy prohibits the merge", self.said)
        self.assertIn("v2-2026-12-06/report.md", self.said)


class RedCi(Nights):
    PATH = "red CI"

    def test_green_ci_at_once(self):
        first = without(FIRST, 2, "CI re-run", "CI red", "CI fix agent done")
        self.assert_only_missing(self.PATH, "no `CI re-run`", first=first)

    def test_a_fix_agent_that_gave_up(self):
        first = [
            (t, "CI fix agent blocked" if e == "CI fix agent done" else e, f) for t, e, f in FIRST
        ]
        self.assert_only_missing(self.PATH, "no `CI fix agent done`", first=first)

    def test_two_re_runs_before_the_fix(self):
        at = FIRST.index((2, "CI re-run", {"checks": "changes"}))
        first = [*FIRST[:at], FIRST[at], *FIRST[at:]]
        self.assert_only_missing(self.PATH, "2 re-runs", first=first)

    def test_github_shows_no_second_attempt(self):
        github = FakeGitHub()
        github.runs = [{"run_attempt": 1, "conclusion": "failure"}]
        self.assert_only_missing(self.PATH, "GitHub", github=github)


class MovedBranch(Nights):
    PATH = "night branch moved"

    def test_a_ticket_that_merged_without_a_rebase(self):
        first = without(FIRST, 2, "rebased", "rebase agent done")
        self.assert_only_missing(self.PATH, "no `rebased`", first=first)

    def test_a_rebase_that_was_never_pushed(self):
        first = FIRST[: FIRST.index((2, "rebase agent done", {}))]
        first += [(2, "stopped", {"words": "can't resolve"}), *CUT_TICKET, *REST]
        also = [Waiting.PATH]  # its blocker never merged
        why = "no `pushed` event after `rebased`"
        self.assert_only_missing(self.PATH, why, also, first=first)

    def test_a_rebase_onto_a_commit_the_setup_did_not_make(self):
        github = FakeGitHub()
        github.commits = [("abc1234ff", "Someone else's commit"), ("def5678aa", smoke.MOVED)]
        self.assert_only_missing(self.PATH, "abc1234", github=github)

    def test_a_second_rebase_is_said(self):
        at = FIRST.index((2, "rebase agent done", {}))
        again = [(2, "pushed", {}), (2, "rebased", {"onto": "abc1234", "conflicts": []})]
        code, _ = self.check(first=[*FIRST[: at + 1], *again, *FIRST[at + 1 :]])
        self.assertEqual(code, 0)
        self.assertIn("rebased 2 times", self.said)


class RefusedMerge(Nights):
    PATH = "GitHub refused"

    def test_a_ticket_stopped_before_its_merge(self):
        first = [e for e in FIRST if e != (3, "CI green", {})]
        self.assert_only_missing(self.PATH, "not right after `CI green`", first=first)

    def test_a_ticket_that_merged(self):
        first = [
            (3, "merged", {"pr": f"{PR}7"}) if e == (3, "stopped", {"words": REFUSAL}) else e
            for e in FIRST
        ]
        self.assert_only_missing(self.PATH, "no `stopped`", first=first)

    def test_a_night_that_did_not_go_on(self):
        first = [e for e in FIRST if e[0] not in (4, 6)]
        also = [Waiting.PATH]
        self.assert_only_missing(self.PATH, "no ticket started after", also, first=first)

    def test_github_shows_the_pr_merged_or_without_the_words(self):
        for change, why in (({"state": "MERGED"}, "MERGED"), ({"comments": []}, "comment")):
            github = FakeGitHub()
            github.prs[f"{PR}9"].update(change)
            self.assert_only_missing(self.PATH, why, github=github)


class Waiting(Nights):
    PATH = "waited for another"

    def test_a_ticket_that_never_started(self):
        first = [e for e in FIRST if e not in WAITING_TICKET]
        self.assert_only_missing(self.PATH, "no `started`", first=first)

    def test_a_ticket_that_started_before_its_blocker_merged(self):
        first = [e for e in FIRST if e not in WAITING_TICKET]
        first[6:6] = WAITING_TICKET
        self.assert_only_missing(self.PATH, "before #2 merged", first=first)

    def test_a_ticket_built_without_its_blockers_work(self):
        github = FakeGitHub()
        github.waiting = [("6666666aa", "Delete")]
        self.assert_only_missing(self.PATH, "without #2's work", github=github)


class CutOff(Nights):
    PATH = "cut off"

    def test_a_night_never_resumed(self):
        first = without(FIRST, "night", "stopped", "resumed")
        self.assert_only_missing(self.PATH, "no `resumed`", first=first)

    def test_a_night_cut_between_two_tickets(self):
        cut = [e for e in CUT_TICKET if e[0] == "night"]
        first = [*FIRST[:5], *RED_TICKET, *cut, *(e for e in CUT_TICKET if e not in cut), *REST]
        self.assert_only_missing(self.PATH, "#3 wasn't going", first=first)

    def test_a_resume_that_did_not_reach_the_end(self):
        first = without(FIRST, "night", "ended")
        self.assert_only_missing(self.PATH, "no `ended`", first=first)

    def test_a_resume_that_left_the_old_pr_open(self):
        github = FakeGitHub()
        github.prs[f"{PR}7"]["state"] = "OPEN"
        self.assert_only_missing(self.PATH, "2 PRs", github=github)


class SecondNight(Nights):
    PATH = "second night"

    def test_no_second_night(self):
        self.assert_only_missing(self.PATH, "no second night", second=None)

    def test_a_ticket_of_the_first_night_started_again(self):
        second = [*SECOND[:-1], (4, "started", {}), (4, "stopped", {"words": "?"}), SECOND[-1]]
        self.assert_only_missing(self.PATH, "#4", second=second)

    def test_a_second_night_that_did_not_end(self):
        self.assert_only_missing(self.PATH, "no `ended`", second=SECOND[:-1])

    def test_a_first_night_with_no_night_pr(self):
        first = without(FIRST, "night", "night PR opened")
        self.assert_only_missing(self.PATH, "no `night PR opened`", first=first)

    def test_a_night_pr_closed_before_the_second_night_or_opened_after_it(self):
        for change in ({"closedAt": "2026-12-06T01:30:00Z"}, {"createdAt": "2026-12-06T02:30:00Z"}):
            github = FakeGitHub()
            github.prs[f"{PR}8"].update(change)
            self.assert_only_missing(self.PATH, "wasn't open", github=github)

    def test_a_night_pr_merged_after_it_still_counts(self):
        github = FakeGitHub()
        github.prs[f"{PR}8"]["closedAt"] = "2026-12-06T09:00:00Z"
        self.assertEqual(self.check(github=github)[0], 0, self.said)


class NoNight(unittest.TestCase):
    def test_a_repo_with_no_night_says_so(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(setup, "STATE", Path(tmp)),
            self.assertRaises(SystemExit) as e,
        ):
            smoke.main(["check", REPO])
        self.assertIn("no night", str(e.exception.code))


if __name__ == "__main__":
    unittest.main()
