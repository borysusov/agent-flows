"""Tests for bench/setup.py. No network: `gh` is faked. Run: python3 -m unittest discover -s bench"""

import contextlib
import copy
import io
import json
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import setup  # noqa: E402

SPEC = {"labels": ["spec"]}
TICKETS = [{"key": "T1"}, {"key": "T2"}, {"key": "T3"}]  # issues #1 (spec), #2, #3, #4
OWNER = "OWNER"
SIGNED = "🤖 Written by night-flow, an AI agent workflow"  # the night's own comments end so


def issue(title, labels, blocked_by=(), parent=1, comments=()):
    return {
        "title": title,
        "body": f"body of {title}",
        "labels": list(labels),
        "state": "OPEN",
        "stateReason": "",
        "comments": [{"authorAssociation": a, "body": b} for a, b in comments],
        "blockedBy": list(blocked_by),
        "parent": parent,
    }


def fresh():
    """A bench repo right after `create`: the spec, three tickets, #4 blocked by #3."""
    return {
        "labels": {"spec": "c5def5", "ready-for-agent": "0e8a16"},
        "issues": {
            1: issue("Spec", ["spec"], parent=None),
            2: issue("T1", ["ready-for-agent"]),
            3: issue("T2", ["ready-for-agent"]),
            4: issue("T3", ["ready-for-agent"], blocked_by=[3]),
        },
    }


def prepped():
    """fresh() after prep: answers, notes, two prefactor tickets, labels, links, a closed ticket."""
    r = fresh()
    r["labels"].update({"night-flow:tonight": "0e8a16", "lane:api": "1d76db"})
    i = r["issues"]
    i[1]["comments"] = [
        {"authorAssociation": OWNER, "body": "spec answer"},
        {"authorAssociation": "NONE", "body": "drive-by"},
        {"authorAssociation": OWNER, "body": "## night-flow notes\n\nerrors live in src/errors.js"},
    ]
    i[2]["comments"] = [
        {"authorAssociation": "COLLABORATOR", "body": "T1 answer"},
        {"authorAssociation": OWNER, "body": f"The night starts this again\n\n{SIGNED}\n"},
        {"authorAssociation": OWNER, "body": "night-flow may skip the cache here"},  # the owner's
    ]
    i[2]["labels"] += ["night-flow:tonight", "lane:api"]
    i[2]["blockedBy"] = [5]  # an old ticket blocked by a new one
    i[3]["labels"] += ["night-flow:tonight", "lane:api"]
    i[3]["blockedBy"] = [2]  # a link between old tickets
    i[4]["state"], i[4]["stateReason"] = "CLOSED", "DUPLICATE"
    i[5] = issue("Prefactor: shared lookup", ["ready-for-agent", "night-flow:tonight", "lane:api"])
    i[6] = issue(
        "Prefactor: error class",
        ["ready-for-agent", "night-flow:tonight", "lane:api"],
        blocked_by=[5],
        comments=[(OWNER, "goes first")],
    )
    return r


def arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def args(cmd, flag):
    return [cmd[k + 1] for k, x in enumerate(cmd) if x == flag]


class FakeGh:
    """Stands in for setup.run: holds two repos (me/src, me/dst) in memory, answers reads from
    them, applies writes to them, and records every call."""

    READS = (("gh", "issue", "list"), ("gh", "issue", "view"), ("gh", "label", "list"))

    def __init__(self, src, dst):
        self.repos = {"me/src": copy.deepcopy(src), "me/dst": copy.deepcopy(dst)}
        self.calls = []

    def __call__(self, *cmd, **_):
        self.calls.append(cmd)
        if cmd[:2] == ("gh", "api"):
            return self.api(cmd)
        repo = self.repos[arg(cmd, "-R")]
        issues = repo["issues"]
        if cmd[:3] == ("gh", "issue", "list"):
            return json.dumps(
                [
                    {
                        "number": n,
                        "labels": [{"name": x} for x in i["labels"]],
                        **{k: i[k] for k in ("title", "body", "state", "stateReason")},
                    }
                    for n, i in issues.items()
                ]
            )
        if cmd[:3] == ("gh", "label", "list"):
            return json.dumps(
                [{"name": k, "color": c, "description": ""} for k, c in repo["labels"].items()]
            )
        if cmd[:3] == ("gh", "label", "create"):
            repo["labels"][cmd[3]] = arg(cmd, "--color")
            return ""
        if cmd[:3] == ("gh", "issue", "create"):
            for label in args(cmd, "--label"):
                assert label in repo["labels"], f"no label {label}"
            n = max(issues) + 1
            issues[n] = issue(arg(cmd, "--title"), args(cmd, "--label"), parent=None)
            issues[n]["body"] = arg(cmd, "--body")
            return f"https://github.com/{arg(cmd, '-R')}/issues/{n}"
        i = issues[int(cmd[3])]
        if cmd[:3] == ("gh", "issue", "view"):
            return json.dumps(
                {
                    "comments": i["comments"],
                    "blockedBy": {"nodes": [{"number": b} for b in i["blockedBy"]]},
                    "parent": {"number": i["parent"]} if i["parent"] else None,
                }
            )
        if cmd[:3] == ("gh", "issue", "edit"):
            for child in args(cmd, "--add-sub-issue"):
                issues[int(child)]["parent"] = int(cmd[3])
            i["labels"] = [x for x in i["labels"] if x not in args(cmd, "--remove-label")]
            i["labels"] += args(cmd, "--add-label")
        elif cmd[:3] == ("gh", "issue", "comment"):
            i["comments"].append({"authorAssociation": OWNER, "body": arg(cmd, "--body")})
        elif cmd[:3] == ("gh", "issue", "close"):
            reason = {v: k for k, v in setup.CLOSE_REASONS.items()}[arg(cmd, "--reason")]
            i["state"], i["stateReason"] = "CLOSED", reason
        return ""

    def api(self, cmd):
        _, owner, name, _, n, *rest = cmd[2].split("/")
        issues = self.repos[f"{owner}/{name}"]["issues"]
        if not rest:
            return json.dumps({"id": 1000 + int(n)})
        issues[int(n)]["blockedBy"].append(int(arg(cmd, "-F").split("=")[1]) - 1000)
        return ""

    def writes(self):
        return [
            c
            for c in self.calls
            if c[:3] not in self.READS and not (c[:2] == ("gh", "api") and "-X" not in c)
        ]

    def state(self, repo):
        """What the copy must match: answers instead of raw comments, labels as sets."""
        r = copy.deepcopy(self.repos[repo])
        for i in r["issues"].values():
            i["comments"] = setup.answers(i)
            i["labels"], i["blockedBy"] = sorted(i["labels"]), sorted(i["blockedBy"])
        return r


def cli(*argv, src=None, dst=None, gh=None):
    """Run setup.py's command line with a fake gh; return (fake, stdout)."""
    gh, out = gh or FakeGh(src or prepped(), dst or fresh()), io.StringIO()
    with mock.patch.object(setup, "run", gh), contextlib.redirect_stdout(out):  # noqa: SIM117
        with mock.patch.object(setup, "plan", return_value=(SPEC, TICKETS)):
            setup.main(list(argv))
    return gh, out.getvalue()


def plain_snapshot(**over):
    """What snapshot() returns for a plain bench repo made from TICKETS (T3 blocked by T2)."""
    s = {
        "main": "a" * 40,
        "settings": {"allow_auto_merge": False, "allow_rebase_merge": True, "visibility": "public"},
        "required_checks": [],
        "config_file": False,
        "issues": [
            {"number": 1, "title": "Spec", "labels": ["spec"], "blockedBy": []},
            {"number": 2, "title": "T1", "labels": ["ready-for-agent"], "blockedBy": []},
            {"number": 3, "title": "T2", "labels": ["ready-for-agent"], "blockedBy": []},
            {"number": 4, "title": "T3", "labels": ["ready-for-agent"], "blockedBy": [3]},
        ],
    }
    s.update(over)
    return s


PLAIN_TICKETS = [
    {"key": "T1", "title": "T1", "body": "b", "blockedBy": []},
    {"key": "T2", "title": "T2", "body": "b", "blockedBy": []},
    {"key": "T3", "title": "T3", "body": "b", "blockedBy": ["T2"]},
]


class Verify(unittest.TestCase):
    def verify(self, snap):
        out = io.StringIO()
        with (
            mock.patch.object(setup, "snapshot", return_value=snap),
            mock.patch.object(setup, "plan", return_value=(SPEC, PLAIN_TICKETS)),
            contextlib.redirect_stdout(out),
        ):
            setup.verify("me/repo")
        return out.getvalue()

    def test_a_plain_repo_passes(self):
        out = self.verify(plain_snapshot())
        self.assertIn("auto-merge off", out)
        self.assertIn("night/**: none", out)
        self.assertIn(".night-flow.json: none", out)
        self.assertTrue(out.rstrip().endswith("OK"))

    def test_fails_on_auto_merge(self):
        settings = {"allow_auto_merge": True, "allow_rebase_merge": True, "visibility": "public"}
        with self.assertRaises(SystemExit) as e:
            self.verify(plain_snapshot(settings=settings))
        self.assertIn("auto-merge is on", str(e.exception))

    def test_fails_on_a_ruleset(self):
        with self.assertRaises(SystemExit) as e:
            self.verify(plain_snapshot(required_checks=["test"]))
        self.assertIn("a ruleset requires ['test']", str(e.exception))

    def test_fails_on_a_config_file(self):
        with self.assertRaises(SystemExit) as e:
            self.verify(plain_snapshot(config_file=True))
        self.assertIn(".night-flow.json is committed", str(e.exception))


class Create(unittest.TestCase):
    def test_makes_a_plain_repo(self):
        calls = []

        def run(*cmd, **_):
            calls.append(cmd)
            if cmd[:3] == ("gh", "issue", "create"):
                return f"https://github.com/me/repo/issues/{sum(c[:3] == cmd[:3] for c in calls)}"
            return "a" * 40 if cmd[:2] == ("git", "rev-parse") else ""

        absent = mock.Mock(returncode=1)
        spec = {"title": "Spec", "bodyFile": "spec.md", "labels": ["spec"]}
        with (
            mock.patch.object(setup, "run", run),
            mock.patch.object(setup, "api", return_value={"id": 7}) as api,
            mock.patch.object(setup, "verify") as verify,
            mock.patch.object(setup.subprocess, "run", return_value=absent),
            mock.patch.object(setup, "plan", return_value=(spec, PLAIN_TICKETS)),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            setup.create("me/repo")
        paths = [c.args[0] for c in api.call_args_list]
        self.assertFalse([x for x in paths if "rulesets" in x or x == "repos/me/repo"], paths)
        flat = [str(a) for c in api.call_args_list for a in c.args]
        self.assertFalse([a for a in flat if "allow_auto_merge" in a])
        verify.assert_called_once_with("me/repo")

    def test_the_seed_has_no_config_file(self):
        self.assertFalse((setup.SEED / setup.CONFIG_FILE).exists())


class CopyPrep(unittest.TestCase):
    def test_without_yes_prints_every_write_and_writes_nothing(self):
        gh, out = cli("copy-prep", "me/src", "me/dst")
        self.assertEqual(gh.writes(), [])
        for line in (
            "writes to me/dst, copied from me/src",
            "label lane:api: create, color 1d76db",
            "label night-flow:tonight: create",
            "#5: create 'Prefactor: shared lookup', labels lane:api, night-flow:tonight, ready-for-agent",
            "#6: create 'Prefactor: error class'",
            "#5: sub-issue of #1",
            "#6: sub-issue of #1",
            "#2: blocked by #5",
            "#3: blocked by #2",
            "#6: blocked by #5",
            "#2: labels +lane:api +night-flow:tonight",
            "#1: comment, 11 chars: spec answer",
            "#1: comment, 49 chars: ## night-flow notes",
            "#2: comment, 9 chars: T1 answer",
            "#2: comment, 34 chars: night-flow may skip the cache here",
            "#6: comment, 10 chars: goes first",
            "#4: close as duplicate",
            "--yes",
        ):
            self.assertIn(line, out)
        self.assertNotIn("drive-by", out)
        self.assertNotIn("starts this again", out)

    def test_with_yes_the_target_matches_the_source(self):
        gh, out = cli("copy-prep", "me/src", "me/dst", "--yes")
        self.assertEqual(gh.state("me/dst"), gh.state("me/src"))
        self.assertIn("compare me/src me/dst", out)

    def test_new_tickets_are_created_before_any_link_points_at_them(self):
        gh, _ = cli("copy-prep", "me/src", "me/dst", "--yes")
        kinds = [c[:3] for c in gh.writes()]
        last_create = max(k for k, c in enumerate(kinds) if c == ("gh", "issue", "create"))
        first_link = min(k for k, c in enumerate(kinds) if c[:2] == ("gh", "api"))
        self.assertLess(last_create, first_link)

    def test_comments_keep_their_order(self):
        gh, _ = cli("copy-prep", "me/src", "me/dst", "--yes")
        bodies = [c[-1] for c in gh.writes() if c[:3] == ("gh", "issue", "comment")]
        self.assertLess(
            bodies.index("spec answer"), bodies.index(next(b for b in bodies if "notes" in b))
        )

    def test_yes_can_come_first(self):
        gh, _ = cli("copy-prep", "--yes", "me/src", "me/dst")
        self.assertEqual(gh.state("me/dst"), gh.state("me/src"))

    def test_stops_when_a_new_ticket_gets_another_number(self):
        gh = FakeGh(prepped(), fresh())
        real = gh.__call__

        def taken(*cmd, **kw):  # someone opens an issue in dst mid-copy
            if cmd[:3] == ("gh", "issue", "create") and 5 not in gh.repos["me/dst"]["issues"]:
                gh.repos["me/dst"]["issues"][5] = issue("someone else's", [])
            return real(*cmd, **kw)

        with self.assertRaises(SystemExit) as e:
            cli("copy-prep", "me/src", "me/dst", "--yes", gh=mock.Mock(side_effect=taken))
        self.assertIn("expected #5", str(e.exception.code))
        self.assertFalse(any(c[:2] == ("gh", "api") and "-X" in c for c in gh.calls))

    def refuses(self, says, src=None, dst=None, target="me/dst"):
        gh = FakeGh(src or prepped(), dst or fresh())
        with self.assertRaises(SystemExit) as e:
            cli("copy-prep", "me/src", target, "--yes", gh=gh)
        self.assertIn(says, str(e.exception.code))
        self.assertEqual(gh.writes(), [])

    def test_refuses_the_same_repo_twice(self):
        self.refuses("same repo", target="me/src")

    def test_refuses_a_target_that_already_has_prep(self):
        # a second --yes would post every answer again
        self.refuses("already has comments", dst=prepped())

    def test_refuses_a_target_with_a_label_prep_sets(self):
        dst = fresh()
        dst["issues"][3]["labels"].append("night-flow:tonight")
        self.refuses("#3 has labels", dst=dst)

    def test_refuses_a_target_with_extra_issues(self):
        dst = fresh()
        dst["issues"][5] = issue("extra", ["ready-for-agent"])
        self.refuses("expected #1-#4 only", dst=dst)

    def test_refuses_a_different_bench(self):
        dst = fresh()
        dst["issues"][2]["title"] = "another ticket"
        self.refuses("not the same bench", dst=dst)

    def test_refuses_a_source_with_a_gap_in_its_numbers(self):
        src = prepped()
        del src["issues"][5]  # a PR took #5, say
        src["issues"][2]["blockedBy"] = []
        src["issues"][6]["blockedBy"] = []
        self.refuses("gap", src=src)

    def test_refuses_a_source_that_dropped_a_link(self):
        src = prepped()
        src["issues"][4]["blockedBy"] = []
        self.refuses("only adds links", src=src)

    def test_refuses_when_there_is_nothing_to_copy(self):
        self.refuses("nothing to copy", src=fresh())


class Prompt(unittest.TestCase):
    SENTENCE = "Comments by the repo owner on these issues are the owner's decisions."

    def prompt(self, run):
        return cli("prompt", run)[1]

    def test_b_clean_carries_no_hint_about_answers(self):
        p = self.prompt("B-clean")
        self.assertIn("cd ~/bench/nf-bench-spec-clean ", p)
        self.assertIn("/mattpocock-skills:implement-spec", p)
        self.assertNotIn("owner", p.lower())
        self.assertNotIn("comment", p.lower())

    def test_b_answers_is_b_clean_plus_the_answers_sentence(self):
        answers = self.prompt("B-answers")
        self.assertIn(self.SENTENCE, answers)
        as_clean = (
            answers.replace(" " + self.SENTENCE, "")
            .replace("nf-bench-spec-answers-2", "nf-bench-spec-clean")
            .replace("b-answers-run.json", "b-clean-run.json")
        )
        self.assertEqual(as_clean, self.prompt("B-clean"))

    def test_a_starts_the_evening_prep(self):
        p = self.prompt("A")
        self.assertIn("cd ~/bench/nf-bench-script ", p)
        self.assertIn("/night-flow:prep", p)
        self.assertIn("--model claude-opus-5-5", p)

    def test_unknown_run_exits_with_usage(self):
        with self.assertRaises(SystemExit) as e:
            cli("prompt", "C")
        self.assertIn("prompt", str(e.exception.code))


class Answers(unittest.TestCase):
    """The blind review scores every run of a batch against one saved text of the owner's answers."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.review = Path(tmp)
        shutil.copy(HERE / "review" / "prompt.md", self.review / "prompt.md")
        patch = mock.patch.object(setup, "REVIEW", self.review)
        patch.start()
        self.addCleanup(patch.stop)

    def test_saves_the_owners_answers_and_the_spec_notes_only(self):
        gh, out = cli("answers", "me/src", "round-1")
        text = (self.review / "round-1-answers.md").read_text()
        for said in (
            "spec answer",
            "errors live in src/errors.js",
            "T1 answer",
            "night-flow may skip the cache here",
            "goes first",
        ):
            self.assertIn(said, text)
        for not_said in ("drive-by", "starts this again"):
            self.assertNotIn(not_said, text)
        self.assertLess(text.index("## #1 Spec"), text.index("## #2 T1"))
        self.assertNotIn("## #3", text)  # no answers there
        self.assertIn("round-1-answers.md", out)
        self.assertFalse(gh.writes())

    def test_never_overwrites_a_batchs_answers(self):
        (self.review / "round-1-answers.md").write_text("scored with this")
        with self.assertRaises(SystemExit):
            cli("answers", "me/src", "round-1")
        self.assertEqual((self.review / "round-1-answers.md").read_text(), "scored with this")

    def test_refuses_a_repo_without_answers(self):
        with self.assertRaises(SystemExit) as e:
            cli("answers", "me/dst", "round-1")
        self.assertIn("no answers", str(e.exception.code))
        self.assertFalse((self.review / "round-1-answers.md").exists())

    def test_the_review_prompt_points_at_the_batchs_answers(self):
        cli("answers", "me/src", "round-1")
        cmd = cli("prompt", "review", "round-1")[1].strip()
        text = shlex.split(cmd)[shlex.split(cmd).index("-p") + 1]
        self.assertIn(str(self.review / "round-1-answers.md"), text)
        self.assertIn("never count it as scope creep", text)
        self.assertIn("whether or not a run saw them", text)
        self.assertNotIn("{answers}", text)
        self.assertIn("--model claude-opus-5-5", cmd)

    def test_no_review_prompt_without_saved_answers(self):
        with self.assertRaises(SystemExit) as e:
            cli("prompt", "review", "round-9")
        self.assertIn("bench/setup.py answers", str(e.exception.code))


class Readme(unittest.TestCase):
    text = (HERE / "README.md").read_text()

    def test_run_commands_come_from_setup_py(self):
        for run in ("A", "B-clean", "B-answers", "review round-1"):
            self.assertIn(f"bench/setup.py prompt {run}", self.text)
        self.assertNotIn("implement-spec The spec", self.text)
        self.assertNotIn("Review all three", self.text)  # the review prompt lives in review/
        self.assertIn(
            "bench/setup.py copy-prep <owner>/nf-r2-default-1 <owner>/nf-r2-default-2 --yes",
            self.text,
        )

    def test_opens_with_the_real_user_flow(self):
        head = self.text[: self.text.index("## What's here")]
        for step in (
            "gh repo clone",
            "claude plugin install night-flow@agent-flows",
            "/night-flow:prep",
            "night-flow start",
        ):
            self.assertIn(step, head)


if __name__ == "__main__":
    unittest.main()
