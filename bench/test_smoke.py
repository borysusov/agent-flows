"""Tests for bench/smoke.py. No network: `gh` is faked; the CI scripts run in a real git repo.
Run: python3 -m unittest discover -s bench"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup  # noqa: E402
import smoke  # noqa: E402
import smoke_paths  # noqa: E402,F401  (it puts night-flow's bin/ on the path)
from nf import config, github, night  # noqa: E402


def arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def args(cmd, flag):
    return [cmd[k + 1] for k, x in enumerate(cmd) if x == flag]


class FakeGh:
    """Stands in for setup.run: one new repo in memory. Applies writes, answers the reads
    `verify` makes, records every call and the seed files at commit time."""

    def __init__(self, repo=None):
        self.calls, self.issues, self.labels, self.seed = [], {}, set(), {}
        # the repo GitHub shows: plain by default; a test may set what a past setup left
        self.repo = {"allow_auto_merge": False, "allow_rebase_merge": True, "visibility": "public"}
        self.repo.update(repo or {})

    def __call__(self, *cmd, cwd=None, **_):
        self.calls.append(cmd)
        if cmd[:2] == ("git", "commit"):
            self.seed = {p: (Path(cwd) / p).read_text() for p in smoke.FILES}
            self.seed["package.json"] = (Path(cwd) / "package.json").exists()
            self.seed[setup.CONFIG_FILE] = (Path(cwd) / setup.CONFIG_FILE).exists()
        if cmd[0] == "git":
            return "abc1234" if "rev-parse" in cmd else ""
        if cmd[:2] == ("gh", "api"):
            return self.api(cmd)
        if cmd[:3] == ("gh", "label", "create"):
            self.labels.add(cmd[3])
        elif cmd[:3] == ("gh", "issue", "create"):
            n = len(self.issues) + 1
            self.issues[n] = {"title": arg(cmd, "--title"), "labels": args(cmd, "--label")}
            self.issues[n]["blockedBy"] = []
            return f"https://github.com/{arg(cmd, '-R')}/issues/{n}"
        elif cmd[:3] == ("gh", "issue", "edit"):
            for label in args(cmd, "--add-label"):
                assert label in self.labels, f"no label {label}"
                self.issues[int(cmd[3])]["labels"].append(label)
        elif cmd[:3] == ("gh", "issue", "list"):
            return json.dumps(
                [
                    {"number": n, "title": i["title"], "body": "", "state": "OPEN"}
                    | {"labels": [{"name": x} for x in i["labels"]]}
                    for n, i in self.issues.items()
                ]
            )
        elif cmd[:3] == ("gh", "issue", "view"):
            blocked_by = self.issues[int(cmd[3])]["blockedBy"]
            return json.dumps({"blockedBy": {"nodes": [{"number": b} for b in blocked_by]}})
        return ""

    def api(self, cmd):
        path = cmd[2]
        if path.endswith("/rules/branches/night/check"):
            checks = [{"context": c} for c in self.repo.get("ruleset", [])]
            rules = [
                {"type": "required_status_checks", "parameters": {"required_status_checks": checks}}
            ]
            return json.dumps(rules if checks else [])
        if path.endswith("/commits/main"):
            return json.dumps({"sha": "abc1234def"})
        if path.endswith("/dependencies/blocked_by"):
            n = int(path.split("/")[-3])
            self.issues[n]["blockedBy"].append(int(arg(cmd, "-F").split("=")[1]) - 1000)
            return ""
        if "/issues/" in path:
            return json.dumps({"id": 1000 + int(path.rsplit("/", 1)[1])})
        if "-X" not in cmd:  # the repo itself
            return json.dumps(
                {k: v for k, v in self.repo.items() if k.startswith(("allow", "vis"))}
            )
        return ""

    def probe(self, *cmd):
        """setup.probe: only the committed config file is looked up this way."""
        self.calls.append(cmd)
        if cmd[:2] == ("gh", "api") and cmd[2].endswith("/contents/" + setup.CONFIG_FILE):
            there = self.repo.get("config_file", False)
            return there, "" if there else "Not Found (HTTP 404)"
        return True, ""

    def writes(self):
        reads = (("gh", "issue", "list"), ("gh", "issue", "view"))
        return [
            c
            for c in self.calls
            if c[0] == "gh"
            and c[:3] not in reads
            and not (c[:2] == ("gh", "api") and "-X" not in c)
        ]


@contextlib.contextmanager
def faked(gh, home):
    """A fake gh with no existing repo, and night-flow's state folder in `home`."""
    absent = mock.Mock(return_value=mock.Mock(returncode=1))  # `gh repo view`: no such repo
    with (
        mock.patch.object(setup, "run", gh),
        mock.patch.object(setup, "probe", gh.probe),
        mock.patch.object(setup.subprocess, "run", absent),
        mock.patch.object(setup, "STATE", home / ".night-flow"),
    ):
        yield


def cli(*argv, home=None):
    """Run smoke.py's command line with a fake gh and no existing repo; return (fake, stdout)."""
    gh, out = FakeGh(), io.StringIO()
    with (
        tempfile.TemporaryDirectory() as tmp,
        faked(gh, Path(home or tmp)),
        contextlib.redirect_stdout(out),
    ):
        smoke.main(list(argv))
    return gh, out.getvalue()


class Smoke(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.settings = self.home / ".night-flow" / "me-nf-smoke" / "config.json"

    def test_without_yes_prints_the_plan_and_writes_nothing(self):
        gh, out = cli("me/nf-smoke", home=self.home)
        self.assertEqual(gh.calls, [])
        self.assertFalse(self.settings.parent.exists())
        for line in (
            "me/nf-smoke: a new public repo (GitHub's default settings)",
            f"settings outside the repo, in {self.settings}:",
            '"model": "claude-sonnet-5-5"',
            "#2 API: filter the bookmark list by tag: night-flow:tonight",
            "#5 CLI: export bookmarks as JSON or CSV: night-flow:tonight, blocked by #3",
            "#6 API: delete a bookmark: night-flow:tonight, blocked by #2",
            "--yes",
        ):
            self.assertIn(line, out)

    def test_with_yes_creates_the_repo_and_labels_tonights_tickets(self):
        gh, out = cli("me/nf-smoke", "--yes", home=self.home)
        self.assertIn(("gh", "repo", "create", "me/nf-smoke"), [c[:4] for c in gh.calls])
        self.assertFalse(gh.seed[setup.CONFIG_FILE])  # no committed config
        self.assertEqual(gh.seed["CHANGES.md"], "# Changes\n")
        self.assertTrue(gh.seed["package.json"])  # the rest of the seed is there
        tonight = ["ready-for-agent", "night-flow:tonight"]
        self.assertEqual(
            {n: (i["title"], i["labels"], i["blockedBy"]) for n, i in gh.issues.items()},
            {
                1: (setup.plan()[0]["title"], ["spec"], []),
                2: ("API: filter the bookmark list by tag", tonight, []),
                3: ("CLI: search bookmarks by text", tonight, []),
                4: ("Don't save the same URL twice", tonight, []),
                5: ("CLI: export bookmarks as JSON or CSV", tonight, [3]),
                6: ("API: delete a bookmark", tonight, [2]),
            },
        )
        self.assertIn("\nOK\n", out)  # verify passed on the five tickets
        self.assertIn("labelled #2, #3, #4, #5, #6 for tonight", out)
        self.assertIn(f"wrote the night's settings to {self.settings}", out)

    def test_creates_every_label_a_night_checks_for_at_its_start(self):
        gh, _ = cli("me/nf-smoke", "--yes", home=self.home)
        self.assertEqual(set(github.LABELS) - gh.labels, set())

    def test_tickets_with_other_numbers_than_the_ci_expects_stop(self):
        with (
            mock.patch.object(setup, "create", return_value={"T2": 3}),
            self.assertRaises(SystemExit) as e,
        ):
            cli("me/nf-smoke", "--yes", home=self.home)
        self.assertIn("CI expects", str(e.exception.code))

    def test_changes_no_repo_setting_and_adds_no_ruleset(self):
        gh, _ = cli("me/nf-smoke", "--yes", home=self.home)
        changes = [c for c in gh.calls if c[:2] == ("gh", "api") and "-X" in c]
        self.assertEqual([c for c in changes if not c[2].endswith("/dependencies/blocked_by")], [])
        self.assertNotIn("rulesets", " ".join(" ".join(c) for c in gh.calls))

    def test_settings_go_outside_the_repo_where_night_flow_reads_them(self):
        cli("me/nf-smoke", "--yes", home=self.home)
        github_repo = mock.Mock(repo="me/nf-smoke")
        self.assertEqual(self.settings.parent, night.nights(github_repo, self.home))
        cfg = config.load(self.settings.parent)
        self.assertEqual(cfg["model"], "claude-sonnet-5-5")
        self.assertEqual(cfg["maxFixTries"], 2)

    def test_a_past_nights_state_stops_before_any_write(self):
        self.settings.parent.mkdir(parents=True)
        for argv in (["me/nf-smoke"], ["me/nf-smoke", "--yes"]):
            gh = FakeGh()
            with faked(gh, self.home), self.assertRaises(SystemExit) as e:
                smoke.main(argv)
            self.assertIn("cleanup me/nf-smoke", str(e.exception.code))
            self.assertEqual(gh.calls, [])

    def test_prints_this_checkouts_night_flow_and_the_commands_in_order(self):
        _, out = cli("me/nf-smoke", "--yes")
        version = json.loads(smoke.PLUGIN_JSON.read_text())["version"]
        self.assertIn(f"The nights run night-flow {version} at abc1234.", out)
        start = f"cd ~/bench/nf-smoke && {smoke.NIGHT_FLOW} start"
        commands = [
            x for x in out.splitlines() if x.startswith(("gh repo clone", "cd ", str(HERE)))
        ]
        self.assertEqual(
            commands,
            [
                "gh repo clone me/nf-smoke ~/bench/nf-smoke",
                f"{HERE / 'smoke.py'} cut me/nf-smoke",
                f"{start} --resume",
                start,
                f"{HERE / 'smoke.py'} check me/nf-smoke",
                f"{HERE / 'setup.py'} cleanup me/nf-smoke --yes",
            ],
        )

    def test_keep_prints_no_cleanup_step(self):
        _, out = cli("me/nf-smoke", "--yes", "--keep")
        self.assertIn("--keep: the repo, its clone and its night state stay", out)
        self.assertNotIn("Once both are in the PR", out)

    def test_a_name_the_cleanup_would_refuse_needs_keep(self):
        with self.assertRaises(SystemExit) as e:
            cli("me/smoke", "--yes")
        self.assertIn("--keep", str(e.exception.code))
        gh, _ = cli("me/smoke", "--keep")  # dry run: allowed, writes nothing
        self.assertEqual(gh.calls, [])

    def test_says_when_the_plugin_has_uncommitted_changes(self):
        def git(*cmd, **_):
            return " M plugins/night-flow/bin/night-flow" if "status" in cmd else "abc1234"

        with mock.patch.object(setup, "run", side_effect=git):
            self.assertIn("plus uncommitted changes", smoke.commands("me/nf-smoke"))

    def test_an_existing_repo_stops_before_any_write(self):
        gh, there = FakeGh(), mock.Mock(return_value=mock.Mock(returncode=0))
        with faked(gh, self.home), mock.patch.object(setup.subprocess, "run", there):  # noqa: SIM117
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
                smoke.main(["me/nf-smoke", "--yes"])
        self.assertIn("already exists", str(e.exception.code))
        self.assertEqual(gh.writes(), [])
        self.assertFalse(self.settings.parent.exists())

    def test_bad_arguments_print_usage(self):
        for argv in ([], ["nf-smoke"], ["me/a", "me/b"], ["--yes"], ["cut"], ["check", "nf-x"]):
            with self.assertRaises(SystemExit) as e:
                cli(*argv)
            self.assertIn("bench/smoke.py <owner>/nf-<name>", str(e.exception.code))


class Verify(unittest.TestCase):
    """`bench/setup.py verify` passes only a plain repo."""

    def verify(self, **repo):
        gh = FakeGh(repo)
        for n, title in enumerate([setup.plan()[0]["title"], "T"], 1):
            gh.issues[n] = {"title": title, "labels": ["ready-for-agent"], "blockedBy": []}
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, faked(gh, Path(tmp)):  # noqa: SIM117
            with contextlib.redirect_stdout(out):
                setup.verify("me/nf-x", [{"key": "T", "title": "T", "blockedBy": []}])
        return out.getvalue()

    def test_a_plain_repo_passes(self):
        out = self.verify()
        self.assertIn("auto-merge off, checks a ruleset requires on night/**: none", out)
        self.assertIn(".night-flow.json: none", out)
        self.assertTrue(out.endswith("OK\n"))

    def test_any_night_flow_setup_fails(self):
        for repo, says in (
            ({"allow_auto_merge": True}, "auto-merge is on"),
            ({"ruleset": ["test"]}, "a ruleset requires ['test'] on night/**"),
            ({"config_file": True}, ".night-flow.json is committed"),
        ):
            with self.assertRaises(SystemExit) as e:
                self.verify(**repo)
            self.assertIn(says, str(e.exception.code))


class Config(unittest.TestCase):
    """The smoke's settings must pass night-flow's own checks: a wrong key is ignored silently."""

    def test_every_setting_is_one_night_flow_takes(self):
        for key, value in smoke.CONFIG.items():
            self.assertIn(key, config.DEFAULTS)
            self.assertEqual(config.wrong(key, value), "")

    def test_the_label_is_the_nights(self):
        self.assertEqual(smoke.TONIGHT, github.TONIGHT)


GH = """#!/bin/sh
echo "$*" >> "$GH_LOG"
case "$*" in
  "pr view"*) cat "$GH_STATE" ;;
  *comments*"--jq length") cat "$GH_STATE" ;;
  *files*) echo "src/my cli.js 12" ;;
esac
"""


class Scripts(unittest.TestCase):
    """The scripts the repo's CI runs, through bash as Actions runs them, in a real git repo with
    a fake `gh`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.origin, self.repo = self.tmp / "origin.git", self.tmp / "repo"
        self.log, self.state = self.tmp / "gh.log", self.tmp / "state"
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin" / "gh").write_text(GH)
        (self.tmp / "bin" / "gh").chmod(0o755)
        self.git("init", "-q", "--bare", str(self.origin), cwd=self.tmp)
        self.git("init", "-q", "-b", "night/2026-12-06", str(self.repo), cwd=self.tmp)
        self.git("remote", "add", "origin", str(self.origin))
        self.write("# Changes\n")
        self.git("add", "-A")
        self.commit("seed")
        self.git("push", "-q", "origin", "HEAD")

    def git(self, *cmd, cwd=None, check=True):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        cmd = ["git", *who, *cmd]
        return subprocess.run(
            cmd, cwd=cwd or self.repo, check=check, capture_output=True, text=True
        )

    def commit(self, message):
        self.git("commit", "-q", "-am", message)

    def write(self, text):
        (self.repo / "CHANGES.md").write_text(text)

    def script(self, text, says=""):
        self.state.write_text(says + "\n")
        env = {
            **os.environ,
            "PATH": f"{self.tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "GH_LOG": str(self.log),
            "GH_STATE": str(self.state),
            **{"PR": "6", "REPO": "me/nf-smoke", "BASE": "night/2026-12-06", "HEAD": "abc1234"},
        }
        cmd = ["bash", "-e", "-c", text]
        return subprocess.run(
            cmd, cwd=self.repo, env=env, capture_output=True, text=True, check=False
        )

    def test_the_gate_fails_until_changes_has_the_prs_line(self):
        for text in ("# Changes\n", "- #2 filter by tag\n", "- PR #61: something else\n"):
            self.write(text)
            r = self.script(smoke.GATE)
            self.assertEqual(r.returncode, 1)
            self.assertIn("- PR #6: <what changed>", r.stdout)
        self.write("# Changes\n\n- PR #6: filter by tag\n")
        self.assertEqual(self.script(smoke.GATE).returncode, 0)

    def test_the_move_conflicts_with_a_ticket_that_added_its_line(self):
        self.git("checkout", "-q", "-b", "ticket/2")
        for theirs in ("# Changes\n\n- PR #6: x\n", "# Changes\n- PR #6: x\n"):
            self.write(theirs)
            self.commit("line")
        self.git("checkout", "-q", "night/2026-12-06")
        r = self.script(smoke.MOVE, "CONFLICTING")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        moved = self.git("log", "--format=%s", "-1", "night/2026-12-06", cwd=self.origin).stdout
        self.assertEqual(moved.strip(), smoke.MOVED)
        self.git("checkout", "-q", "ticket/2")
        self.assertNotEqual(self.git("rebase", "night/2026-12-06", check=False).returncode, 0)
        self.assertIn("UU CHANGES.md", self.git("status", "--porcelain").stdout)

    def test_the_night_branch_moves_once(self):
        for _ in range(2):  # the rebased ticket's CI runs it again
            self.assertEqual(self.script(smoke.MOVE, "CONFLICTING").returncode, 0)
        count = self.git("rev-list", "--count", "night/2026-12-06", cwd=self.origin).stdout
        self.assertEqual(count.strip(), "2")

    def test_the_thread_is_on_a_changed_line_of_the_pr(self):
        r = self.script(smoke.THREAD, "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        sent = self.log.read_text()
        for part in (
            "pulls/6/comments -f body=",
            "commit_id=abc1234",
            "path=src/my cli.js -F line=12 ",
        ):
            self.assertIn(part, sent)

    def test_a_pr_with_a_thread_gets_no_second_one(self):
        self.assertEqual(self.script(smoke.THREAD, "1").returncode, 0)
        self.assertNotIn("body=", self.log.read_text())


class Workflows(unittest.TestCase):
    """The workflow files: each path's job runs for its own ticket's PR only."""

    def test_each_job_is_for_one_ticket(self):
        changes, thread = smoke.CHANGES_CI, smoke.THREAD_CI
        self.assertEqual(changes.count("if: github.head_ref == 'ticket/2'"), 1)
        self.assertIn("  outside:\n    needs: changes\n", changes)
        self.assertIn("if: github.head_ref == 'ticket/3'", thread)

    def test_each_script_sits_whole_in_its_step(self):
        for script, text in (
            (smoke.GATE, smoke.CHANGES_CI),
            (smoke.MOVE, smoke.CHANGES_CI),
            (smoke.THREAD, smoke.THREAD_CI),
        ):
            block = text.split("      - run: |\n")[2 if script is smoke.MOVE else 1]
            lines = [x[10:] for x in block.split("\n\n")[0].splitlines()]
            self.assertEqual("\n".join(lines) + "\n", script)


class SlowCheck(unittest.TestCase):
    """#417: the smoke repo asks for a check of about 2 minutes before each commit, so a smoke
    night shows its agents wait for a long check in the foreground."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        shutil.copytree(setup.SEED / "src", self.repo / "src")
        for path, text in smoke.FILES.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)

    def check(self, seconds="0"):
        return subprocess.run(
            ["sh", smoke.SLOW_CHECK],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "SLOW_CHECK_SECONDS": seconds},
        )

    def test_the_repo_s_agents_md_asks_for_it_before_each_commit(self):
        agents = smoke.FILES["AGENTS.md"]
        self.assertTrue(agents.startswith((setup.SEED / "AGENTS.md").read_text()))
        self.assertIn(f"`sh {smoke.SLOW_CHECK}`", agents)
        self.assertIn("about 2 minutes", agents)

    def test_it_takes_about_2_minutes(self):
        self.assertIn("${SLOW_CHECK_SECONDS:-120}", smoke.FILES[smoke.SLOW_CHECK])

    def test_it_passes_on_the_seed(self):
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("slow check: ok", r.stdout)

    def test_it_fails_on_a_file_that_does_not_parse(self):
        (self.repo / "src" / "broken.js").write_text("if (\n")
        r = self.check()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("slow check: ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
