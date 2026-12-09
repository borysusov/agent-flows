"""Tests for bench/smoke.py. No network: `gh` is faked; the CI gate runs in a real git repo.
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

sys.path.insert(0, str(smoke.NIGHT_FLOW.parent))  # bin/night-flow runs the nightflow package
import nightflow as nf  # noqa: E402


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
        mock.patch.object(setup, "STATE", home / nf.HOME_DIR),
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
            "me/nf-smoke: a new plain public repo (GitHub's defaults)",
            f"settings outside the repo, in {self.settings}:",
            '"model": "claude-sonnet-5-5"',
            "T2 API: filter the bookmark list by tag: night-flow:tonight, lane:api",
            "T3 CLI: search bookmarks by text: night-flow:tonight, lane:cli, night-flow:tests-off",
            "blocked by T2",
            "--yes",
        ):
            self.assertIn(line, out)

    def test_with_yes_creates_a_plain_repo_and_labels_tonights_tickets(self):
        gh, out = cli("me/nf-smoke", "--yes", home=self.home)
        self.assertIn(("gh", "repo", "create", "me/nf-smoke"), [c[:4] for c in gh.calls])
        self.assertFalse(gh.seed[setup.CONFIG_FILE])  # no committed config
        self.assertEqual(gh.seed["CHANGES.md"], "# Changes\n")
        self.assertTrue(gh.seed["package.json"])  # the rest of the seed is there
        titles = {t["key"]: t["title"] for t in setup.plan()[1]}
        self.assertEqual(
            gh.issues,
            {
                1: {"title": setup.plan()[0]["title"], "labels": ["spec"], "blockedBy": []},
                2: {
                    "title": titles["T2"],
                    "labels": ["ready-for-agent", "night-flow:tonight", "lane:api"],
                    "blockedBy": [],
                },
                3: {
                    "title": titles["T3"],
                    "labels": [
                        "ready-for-agent",
                        "night-flow:tonight",
                        "lane:cli",
                        "night-flow:tests-off",
                    ],
                    "blockedBy": [],
                },
                4: {
                    "title": titles["T10"],
                    "labels": ["ready-for-agent", "night-flow:tonight", "night-flow:tests-off"],
                    "blockedBy": [2],
                },
            },
        )
        self.assertIn("\nOK\n", out)  # verify passed on the three tickets
        self.assertIn("labelled #2, #3, #4 for tonight", out)
        self.assertIn(f"wrote the night's settings to {self.settings}", out)

    def test_changes_no_repo_setting_and_adds_no_ruleset(self):
        gh, _ = cli("me/nf-smoke", "--yes", home=self.home)
        changes = [c for c in gh.calls if c[:2] == ("gh", "api") and "-X" in c]
        self.assertEqual([c for c in changes if not c[2].endswith("/dependencies/blocked_by")], [])
        self.assertNotIn("rulesets", " ".join(" ".join(c) for c in gh.calls))

    def test_settings_go_outside_the_repo_where_night_flow_reads_them(self):
        cli("me/nf-smoke", "--yes", home=self.home)
        self.assertEqual(self.settings, nf.repo_dir(self.home, "me/nf-smoke") / nf.REPO_SETTINGS)
        self.assertEqual(json.loads(self.settings.read_text()), smoke.CONFIG)
        cfg, sources = nf.load_config(self.home / "clone", self.home, "me/nf-smoke")
        self.assertEqual(cfg["model"], "claude-sonnet-5-5")
        self.assertEqual(sources["model"], "per-repo")
        self.assertIsNone(cfg["requiredChecks"])  # every check that runs on the PR

    def test_a_past_nights_state_stops_before_any_write(self):
        self.settings.parent.mkdir(parents=True)
        for argv in (["me/nf-smoke"], ["me/nf-smoke", "--yes"]):
            gh = FakeGh()
            with faked(gh, self.home), self.assertRaises(SystemExit) as e:
                smoke.main(argv)
            self.assertIn("cleanup me/nf-smoke", str(e.exception.code))
            self.assertEqual(gh.calls, [])

    def test_prints_this_checkouts_night_flow_and_its_version(self):
        _, out = cli("me/nf-smoke", "--yes")
        version = json.loads(smoke.PLUGIN_JSON.read_text())["version"]
        self.assertIn(f"The night runs night-flow {version} at abc1234.", out)
        self.assertIn(
            "gh repo clone me/nf-smoke ~/bench/nf-smoke && "
            f"cd ~/bench/nf-smoke && {smoke.NIGHT_FLOW} start",
            out,
        )
        self.assertIn(f"cd ~/bench/nf-smoke && {smoke.NIGHT_FLOW} report", out)
        self.assertTrue(out.rstrip().endswith(f"{smoke.SETUP} cleanup me/nf-smoke --yes"))
        self.assertIn("Once the report is in the PR", out)

    def test_keep_prints_no_cleanup_step(self):
        _, out = cli("me/nf-smoke", "--yes", "--keep")
        self.assertIn("--keep: the repo, its clone and its night state stay", out)
        self.assertNotIn("Once the report is in the PR", out)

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
        for argv in ([], ["nf-smoke"], ["me/a", "me/b"], ["--yes"]):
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
    """The smoke config must pass night-flow's own checks: a wrong key is ignored silently."""

    def test_every_key_is_one_night_flow_reads(self):
        self.assertEqual(set(smoke.CONFIG) - set(nf.DEFAULTS), set())

    def test_night_flow_accepts_it(self):
        self.assertIsNone(nf.config_error({**nf.DEFAULTS, **smoke.CONFIG}))

    def test_the_seed_has_ci_on_night_prs_and_the_gate_runs_in_it(self):
        # #262: a night needs CI on its PRs; the gate is a CI check, not a setting
        seed = setup.SEED / ".github" / "workflows" / "ci.yml"
        base = "night/2026-12-06"
        self.assertEqual(nf.ci_files([("ci.yml", seed.read_text())], base), ["ci.yml"])
        path, text = next((p, t) for p, t in smoke.FILES.items() if p.startswith(".github/"))
        name = path.rsplit("/", 1)[-1]
        self.assertEqual(nf.ci_files([(name, text)], base), [name])
        self.assertIn(smoke.GATE, text)

    def test_labels_are_the_ones_night_flow_reads(self):
        self.assertEqual(smoke.LABEL, nf.TONIGHT)
        self.assertIn(nf.TESTS_OFF, smoke.LABELS)

    def test_every_ticket_label_has_a_color(self):
        used = {x for t in smoke.TICKETS.values() for x in t["labels"]}
        self.assertEqual(used - set(smoke.LABELS), set())

    def test_tickets_run_side_by_side_until_the_blocked_one(self):
        """T2 and T3 start together (so one must rebase), T10 waits for T2."""
        issues = [
            nf.Candidate(
                number=n,
                title=key,
                state="OPEN",
                labels=(smoke.LABEL, *t["labels"]),
                assignees=(),
                blockers=(2,) if t["blockedBy"] else (),
                has_branch=False,
                sub_issues=0,
            )
            for n, (key, t) in enumerate(smoke.TICKETS.items(), 2)
        ]
        starts = nf.plan(issues, {}, nf.CAP, smoke.LABEL).starts
        self.assertEqual([c.number for c in starts], [2, 3])


class Gate(unittest.TestCase):
    """The CI gate in a real git repo, through the shell, as its workflow step runs it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        (self.repo / "CHANGES.md").write_text("# Changes\n")

    def git(self, *cmd):
        subprocess.run(["git", *cmd], cwd=self.repo, check=True, capture_output=True)

    def gate(self, env=None):
        """The gate on this repo's branch; `env` replaces the environment (a PR run's)."""
        if env is None:  # this repo's own CI sets GITHUB_HEAD_REF: leave it out
            env = {k: v for k, v in os.environ.items() if k != "GITHUB_HEAD_REF"}
        return subprocess.run(
            smoke.GATE,
            shell=True,
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    def test_a_ticket_fails_until_changes_has_its_line(self):
        self.git("checkout", "-q", "-b", "ticket/12-filter-by-tag")
        r = self.gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("- #12 <what changed>", r.stdout)
        (self.repo / "CHANGES.md").write_text("# Changes\n\n- #1 something else\n")
        self.assertNotEqual(self.gate().returncode, 0)
        (self.repo / "CHANGES.md").write_text("# Changes\n\n- #12 filter by tag\n")
        self.assertEqual(self.gate().returncode, 0)

    def test_on_a_pr_it_reads_the_branch_from_github_head_ref(self):
        # a pull_request run checks out the merge commit, detached: no current branch
        env = {**os.environ, "GITHUB_HEAD_REF": "ticket/12-filter-by-tag"}
        self.assertNotEqual(self.gate(env).returncode, 0)
        env["GITHUB_HEAD_REF"] = "review-fix/2026-12-06-0700"
        self.assertEqual(self.gate(env).returncode, 0)

    def test_other_branches_pass(self):
        self.git("checkout", "-q", "-b", "review-fix/2026-12-06-0700")
        self.assertEqual(self.gate().returncode, 0)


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
