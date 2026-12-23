"""GitHub with state, for the tests: FakeWorld answers `gh` command lines as GitHub would, over
issues, labels and PRs whose branches live in a real bare origin. A merge moves the base branch
and changes `pr view`; a push makes checks show. Switchable failures (fake_faults.py) make it
fail like the real one. behind_gh() puts it behind the real nf.GitHub."""

import json
import os
import re
import signal
import subprocess
import threading
import time
from unittest import mock

import fake_faults as ff
from fakes import nf

# a closing keyword GitHub honours in a PR body into the default branch, and its issue
CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?) #(\d+)", re.I)
GITHUB = {"GIT_COMMITTER_NAME": "GitHub", "GIT_COMMITTER_EMAIL": "noreply@github.com"}


class GhError(Exception):
    """gh exits 1 and prints this, and `out` on stdout (gh api --include: GitHub's answer)."""

    def __init__(self, err, out=""):
        super().__init__(err)
        self.out = out


def ran(args, out="", err="", code=0):
    return subprocess.CompletedProcess(["gh", *args], code, out, err)


def flag(args, name, default=None):
    """The value after `name` in `args`, else `default`."""
    args = list(map(str, args))
    return args[args.index(name) + 1] if name in args else default


def pick(data, args):
    """`data` (a dict, or a list of them) cut to the fields `--json` names, as gh prints it."""
    fields = flag(args, "--json")
    if not fields:
        return data
    names = fields.split(",")
    if isinstance(data, list):
        return [{k: d.get(k) for k in names} for d in data]
    return {k: data.get(k) for k in names}


class Origin:
    """The bare repo GitHub keeps the branches in: what a merge and a PR's state read."""

    def __init__(self, path):
        self.path = path

    def git(self, *args, env=None, check=True):
        env = {**os.environ, **(env or {})}
        r = subprocess.run(
            ["git", *args], cwd=self.path, capture_output=True, text=True, env=env, check=False
        )
        if check and r.returncode:
            raise GhError(f"git {' '.join(args)}: {r.stderr.strip()}")
        return r

    def sha(self, branch):
        """The head of `branch`, or None when there is none."""
        r = self.git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False)
        return r.stdout.strip() or None

    def conflicts(self, base, head):
        return self.git("merge-tree", "--write-tree", base, head, check=False).returncode == 1

    def behind(self, base, head):
        """Whether `head` lacks a commit of `base`."""
        r = self.git("merge-base", "--is-ancestor", base, head, check=False)
        return r.returncode != 0

    def commits(self, base, head):
        """The commits of `head` not on `base`, oldest first, as `gh pr view --json commits`."""
        out = self.git(
            "log", "--reverse", "--format=%H%x00%aI%x00%s%x00%b%x1e", f"{base}..{head}"
        ).stdout
        rows = [r.strip("\n").split("\x00") for r in out.split("\x1e") if r.strip()]
        return [
            {"oid": o, "authoredDate": d, "messageHeadline": s, "messageBody": b.strip()}
            for o, d, s, b in rows
        ]

    def merge(self, base, head, method, title):
        """Merge `head` into branch `base` as GitHub does for `method`; GitHub commits it."""
        onto = self.sha(base)
        if method == "rebase":
            new = self.replay(onto, head)
        else:
            tree = self.git("merge-tree", "--write-tree", onto, head).stdout.split()[0]
            parents = ["-p", onto] + (["-p", head] if method == "merge" else [])
            new = self.commit(tree, parents, title)
        self.git("update-ref", f"refs/heads/{base}", new, onto)
        return new

    def replay(self, onto, head):
        """`head`'s own commits replayed onto `onto`, each keeping its author: a rebase merge."""
        for c in self.git("rev-list", "--reverse", "--no-merges", head, f"^{onto}").stdout.split():
            tree = self.git(
                "merge-tree", "--write-tree", f"--merge-base={c}^", onto, c
            ).stdout.split()[0]
            who = self.git("log", "-1", "--format=%an%x00%ae%x00%aI%x00%B", c).stdout
            name, email, date, msg = who.split("\x00", 3)
            author = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_AUTHOR_DATE": date}
            onto = self.commit(tree, ["-p", onto], msg.strip(), author)
        return onto

    def commit(self, tree, parents, msg, env=None):
        return self.git(
            "commit-tree", tree, *parents, "-m", msg, env={**GITHUB, **(env or {})}
        ).stdout.strip()


class FakeWorld:
    """GitHub with state behind `gh`: run(args) answers one command line as gh would (a
    CompletedProcess). Issues and labels in memory; PRs whose branches are in `origin` (a bare
    repo's path); checks `ci` runs on each head pushed; merges into origin's branches.

    What a test switches on, besides fail() (fake_faults.py):
    - `lag`: {"pr": n, "merge": n, "checks": n, "label": n}: a new PR, a merge, a head's
      checks or an added label shows only after n reads of that PR or issue;
    - `pushed`: checks of a CI that runs on every push: each head's have already passed when a PR
      first shows it, while those of `ci` start only for the PR;
    - `running`: reads a run shows queued, then in progress, before it completes (2);
    - `concludes`: {check: conclusion} of a check whose runs that don't fail end in another
      conclusion than SUCCESS, such as SKIPPED;
    - `red`: {check: n}: its next n runs fail (a re-run is a run); `statuses`: {context: n}:
      a commit status (no Actions run) that fails on the next n heads it is set on;
      `required`: checks a ruleset requires, which CI may never report (one not in `ci`);
      `strict`: a PR behind its base can't merge; `blocked`: head branch prefixes a ruleset
      blocks from merging;
    - `fork`: gh's default repo is another than origin, with none of its branches;
    - `origin_name`: the repo origin's URL names, when not `repo`; `default_checks`: the check
      runs on the default branch's latest commit;
    - delete(n): issue n is deleted or transferred; when(prefix, action): something a person
      does during the night; hang_cap: seconds a HANG or a STOPPED holds a call, and
      `unhang` lets them go: behind_gh() sets it as the night stops its calls."""

    def __init__(self, origin, repo="o/app", login="night-bot", default="main"):
        self.origin, self.repo, self.login, self.default = Origin(origin), repo, login, default
        self.issues, self.labels, self.prs = {}, {}, {}
        self.ci, self.red, self.required, self.strict, self.fork = ["test"], {}, [], False, False
        self.blocked, self.lag, self.running, self.pushed = (), {}, 2, []
        self.concludes = {}
        self.statuses, self.status_of = {}, {}  # {context: heads it fails on}; (head, context)
        self.origin_name, self.default_checks = None, []  # what origin's URL names; main's checks
        self.workflows = [{"path": ".github/workflows/ci.yml", "name": "CI"}]
        self.faults, self.calls, self.runs, self.hooks = [], [], {}, []
        self.lock = threading.RLock()
        self.clock = time.monotonic
        self.hang_cap, self.unhang = 5.0, threading.Event()

    # -- what a test sets up and reads -------------------------------------------------
    def issue(self, n, title=None, body="", labels=(), state="OPEN"):
        """Add issue `n` (with its labels, which the repo gets too)."""
        for name in labels:
            self.labels.setdefault(name, "")
        self.issues[n] = {
            "number": n,
            "title": title or f"Ticket {n}",
            "body": body,
            "state": state,
            "labels": [[x, 0] for x in labels],  # [name, the read it shows from]
            "assignees": [],
            "comments": [],
            "blockedBy": [],  # the issues that block it: numbers, or another repo's owner/name#n
            "parent": None,  # the number of its parent issue, as GitHub's sub-issues link it
            "subIssues": 0,
            "reads": 0,
            "deleted": False,
        }

    def delete(self, n):
        """Issue `n` is gone from this repo: deleted, or transferred to another."""
        self.issues[n]["deleted"] = True

    def fail(self, match, error, **kw):
        """Switch on a failure mode: a fake_faults.Fault(match, error, **kw). Return it."""
        fault = ff.Fault(match, error, **kw)
        self.faults.append(fault)
        return fault

    def when(self, prefix, action):
        """Call `action()` once, as the first call whose command line starts with `prefix`
        reaches GitHub: something a person does during the night."""
        self.hooks.append([prefix, action])

    def sent(self, prefix):
        """The args of each call so far whose command line starts with `prefix`."""
        return [c for c in self.calls if " ".join(map(str, c)).startswith(prefix)]

    # -- gh --------------------------------------------------------------------------
    def run(self, args):
        """One gh command line `args` (without "gh"), as gh exits and prints it."""
        args = tuple(map(str, args))
        with self.lock:
            self.calls.append(args)
            self.hooked(args)
            fault = next((f for f in self.faults if f.hits(args, self.clock())), None)
        if fault and fault.error == ff.HANG:
            self.unhang.wait(self.hang_cap)
            return ran(args, err=ff.TIMED_OUT, code=1)
        if fault and fault.error == ff.STOPPED and not fault.lands:
            return self.held(args)
        if fault and not fault.lands:
            return ran(args, err=fault.error, code=1)
        with self.lock:
            try:
                out = self.answer(args)
            except GhError as e:
                return ran(args, e.out, str(e), code=1)
        if fault and fault.error == ff.STOPPED:
            return self.held(args)
        if fault:  # it landed, and gh still failed
            return ran(args, err=fault.error, code=1)
        return ran(args, out if isinstance(out, str) else json.dumps(out))

    def held(self, args):
        """A call that holds until the night's stop kills it, then exits as Ctrl+C does."""
        self.unhang.wait(self.hang_cap)
        return ran(args, code=-signal.SIGINT)

    def hooked(self, args):
        line = " ".join(args)
        for hook in [h for h in self.hooks if line.startswith(h[0])]:
            self.hooks.remove(hook)
            hook[1]()

    def answer(self, args):
        key = " ".join(args[:2])
        if args[:1] == ("api",):
            return self.api(args)
        handler = {
            "--version": lambda a: "gh version 2.95.0 (2026-11-04)",
            "auth status": lambda a: f"Logged in to github.com account {self.login}",
            "repo view": self.repo_view,
            "issue view": self.issue_view,
            "issue list": self.issue_list,
            "issue edit": self.issue_edit,
            "issue comment": self.issue_comment,
            "issue close": self.issue_close,
            "label list": self.label_list,
            "label create": self.label_create,
            "label delete": self.label_delete,
            "pr create": self.pr_create,
            "pr list": self.pr_list,
            "pr view": self.pr_view,
            "pr edit": self.pr_edit,
            "pr ready": self.pr_ready,
            "pr comment": self.pr_comment,
            "pr close": self.pr_close,
            "pr merge": self.pr_merge,
            "run list": lambda a: [],
            "run view": lambda a: "test/a.test.js: expected 3, got 4\nFAIL",
            "run rerun": self.run_rerun,
        }.get(key)
        if handler is None:
            raise GhError(f"unknown command {key!r} for the fake world")
        return handler(args)

    def api(self, args):
        """`gh api PATH`: the paths night-flow reads; any other one is a 404, as on GitHub."""
        path = args[1]
        repo = f"repos/{self.repo}/"
        routes = (
            ("rate_limit", self.rate_limit),
            ("user", lambda: self.login),
            ("graphql", lambda: {"data": {"repository": {"branchProtectionRules": {"nodes": []}}}}),
            (repo + "rules/branches/", self.branch_rules),
            (repo + "rulesets?", lambda: []),
            (repo + "actions/workflows?", lambda: {"workflows": self.workflows}),
            (repo + "actions/runs?head_sha=", lambda: self.runs_of(path)),
            (repo + "labels?per_page=100", lambda: self.rest_labels(args)),
        )
        for start, answer in routes:
            if path.startswith(start):
                return answer()
        if re.fullmatch(re.escape(repo) + r"issues/\d+", path):
            return self.rest_issue(path.rsplit("/", 1)[1], args)
        if path.startswith(repo + "commits/"):  # the default branch's: default_checks
            return {"statuses": [], "check_runs": self.default_checks}
        if "/protection/" in path:
            raise GhError(f"HTTP 404: Branch not protected (https://api.github.com/{path})")
        raise GhError(f"HTTP 404: Not Found (https://api.github.com/{path})")

    def rest_issue(self, n, args):
        """`gh api repos/R/issues/N`: the issue, or GitHub's 404, which --include shows."""
        i = self.issues.get(int(n))
        if i is None or i["deleted"]:
            head = "HTTP/2.0 404 Not Found\n\n" if "--include" in args else ""
            body = '{"message":"Not Found","status":"404"}'
            raise GhError("gh: Not Found (HTTP 404)", head + body)
        head = "HTTP/2.0 200 OK\n\n" if "--include" in args else ""
        return head + json.dumps({"number": i["number"], "title": i["title"]})

    def rest_labels(self, args):
        """`gh api repos/R/labels --jq .[].name`: a name a line, of the first page only without
        --paginate."""
        names = list(self.labels)[: None if "--paginate" in args else 100]
        return "".join(f"{name}\n" for name in names)

    def rate_limit(self):
        left = {"limit": 5000, "remaining": 4999, "reset": int(time.time()) + 3600}
        return {"resources": {"core": left, "graphql": left}}

    def branch_rules(self):
        return [
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": c}]},
            }
            for c in self.required
        ]

    def runs_of(self, path):
        """The workflow runs of the head commit `path` names (one page holds them all)."""
        if int(flag(path.replace("&", " &").replace("=", " ").split(), "&page", "1")) > 1:
            return {"workflow_runs": []}
        sha = path.split("head_sha=", 1)[1].split("&", 1)[0]
        return {
            "workflow_runs": [
                {
                    "id": run["id"],
                    "name": "CI",
                    "event": run["event"],
                    "status": self.status(run).lower(),
                    "conclusion": (self.conclusion(run) or "").lower() or None,
                }
                for (head, _), run in self.runs.items()
                if head == sha
            ]
        }

    def repo_view(self, args):
        named = args[2] if len(args) > 2 and not args[2].startswith("-") else None
        if named == str(self.origin.path):  # origin's URL: the repo it names
            named = self.origin_name or self.repo
        return pick(
            {
                "nameWithOwner": named or self.repo,  # another repo by name: as named
                "defaultBranchRef": {"name": self.default},
                "rebaseMergeAllowed": True,
                "squashMergeAllowed": True,
                "mergeCommitAllowed": True,
            },
            args,
        )

    def label_list(self, args):
        found = [{"name": k, "description": v} for k, v in self.labels.items()]
        return found[: int(flag(args, "--limit", 30))]

    # -- issues ----------------------------------------------------------------------
    def live_issue(self, n):
        i = self.issues.get(int(n))
        if i is None or i["deleted"]:
            raise GhError(ff.unresolved_issue(n))
        return i

    def issue_json(self, i):
        return {
            "number": i["number"],
            "title": i["title"],
            "body": i["body"],
            "state": i["state"],
            "labels": [{"name": x} for x, at in i["labels"] if i["reads"] >= at],
            "assignees": [{"login": a} for a in i["assignees"]],
            "comments": i["comments"],
            "parent": {"number": i["parent"]} if i.get("parent") else None,
            "blockedBy": {"nodes": [self.blocker(b) for b in i["blockedBy"]]},
            "subIssuesSummary": {"total": i["subIssues"]},
        }

    def blocker(self, n):
        state = self.issues[n]["state"] if n in self.issues else "OPEN"
        repo, k = n.split("#") if isinstance(n, str) else (self.repo, n)
        url = f"https://github.com/{repo}/issues/{k}"
        return {"number": int(k), "state": state, "url": url}

    def issue_view(self, args):
        i = self.live_issue(args[2])
        out = pick(self.issue_json(i), args)
        i["reads"] += 1
        return out

    def issue_list(self, args):
        state, label = flag(args, "--state", "open").upper(), flag(args, "--label")
        if flag(args, "--search"):  # created since the night started: none
            return []
        found = [
            self.issue_json(i)
            for i in self.issues.values()
            if not i["deleted"] and state in ("ALL", i["state"])
        ]
        if label:
            found = [i for i in found if label in [x["name"] for x in i["labels"]]]
        return pick(found[: int(flag(args, "--limit", 30))], args)

    def issue_edit(self, args):
        i = self.live_issue(args[2])
        login = {"@me": self.login}
        for name in (flag(args, "--add-label") or "").split(","):
            if name and name not in self.labels:
                raise GhError(f"'{name}' not found")
            if name and name not in [x for x, _ in i["labels"]]:
                i["labels"].append([name, i["reads"] + self.lag.get("label", 0)])
        gone = (flag(args, "--remove-label") or "").split(",")
        i["labels"] = [x for x in i["labels"] if x[0] not in gone]
        who = flag(args, "--add-assignee")
        if who and login.get(who, who) not in i["assignees"]:
            i["assignees"].append(login.get(who, who))
        who = flag(args, "--remove-assignee")
        i["assignees"] = [a for a in i["assignees"] if a != login.get(who, who)]
        return f"https://github.com/{self.repo}/issues/{i['number']}"

    def comment(self, i, body):
        i["comments"].append(
            {"author": {"login": self.login}, "authorAssociation": "OWNER", "body": body}
        )

    def issue_comment(self, args):
        self.comment(self.live_issue(args[2]), flag(args, "--body"))
        return f"https://github.com/{self.repo}/issues/{args[2]}#issuecomment-1"

    def issue_close(self, args):
        i = self.live_issue(args[2])
        if flag(args, "--comment"):
            self.comment(i, flag(args, "--comment"))
        i["state"] = "CLOSED"
        return ""

    def label_create(self, args):
        if args[2] in self.labels and "--force" not in args:
            raise GhError(f'label with name "{args[2]}" already exists; use `--force` to update')
        self.labels[args[2]] = flag(args, "--description", "")
        return ""

    def label_delete(self, args):
        if self.labels.pop(args[2], None) is None:
            raise GhError(f'label "{args[2]}" not found')
        return ""

    # -- PRs ---------------------------------------------------------------------------
    def url(self, n):
        return f"https://github.com/{self.repo}/pull/{n}"

    def pr_create(self, args):
        base, head = flag(args, "--base"), flag(args, "--head")
        if self.fork or not self.origin.sha(head) or not self.origin.sha(base):
            raise GhError(ff.no_head(base, head))
        old = next(
            (p for p in self.prs.values() if p["head"] == head and self.pr_state(p) == "OPEN"),
            None,
        )
        if old:
            raise GhError(
                f'a pull request for branch "{head}" into branch "{base}" already exists:\n'
                + self.url(old["number"])
            )
        n = max([*self.issues, *self.prs, 99]) + 1
        self.prs[n] = {
            "number": n,
            "head": head,
            "base": base,
            "title": flag(args, "--title"),
            "body": flag(args, "--body"),
            "draft": "--draft" in args,
            "state": "OPEN",
            "reads": 0,
            "merged_at": None,  # the read it merged on
            "merged": None,  # (head sha, commits) as it merged
            "closed": None,  # its head sha as it closed
            "fork": False,  # from another repo's branch of that name
            "seen": {},  # head sha -> the read its checks started on
            "comments": [],
            "labels": [],
        }
        return self.url(n)

    def live_pr(self, ref):
        n = int(str(ref).rstrip("/").rsplit("/", 1)[-1])
        p = self.prs.get(n)
        if p is None or p["reads"] < self.lag.get("pr", 0):
            if p:
                p["reads"] += 1
            raise GhError(ff.unresolved_pr(n))
        return p

    def pr_state(self, p):
        """OPEN, CLOSED or MERGED as GitHub shows it now: a merge shows after `lag` reads."""
        if p["merged_at"] is not None:
            return "MERGED" if p["reads"] >= p["merged_at"] else "OPEN"
        return p["state"]

    def pr_view(self, args):
        p = self.live_pr(args[2])
        out = pick(self.pr_json(p), args)
        p["reads"] += 1
        return out

    def head_of(self, p):
        """The head commit of `p`: a merged or closed PR keeps its own, whatever its branch does."""
        return p["merged"][0] if p["merged"] else p["closed"] or self.origin.sha(p["head"])

    def pr_json(self, p):
        state = self.pr_state(p)
        head = self.head_of(p)
        commits = p["merged"][1] if p["merged"] else self.origin.commits(p["base"], head)
        merge_state, mergeable = self.merge_state(p, head) if state == "OPEN" else ("UNKNOWN", "")
        return {
            "number": p["number"],
            "url": self.url(p["number"]),
            "state": state,
            "isDraft": p["draft"],
            "headRefName": p["head"],
            "baseRefName": p["base"],
            "headRefOid": head,
            "mergeStateStatus": merge_state,
            "mergeable": mergeable,
            "statusCheckRollup": self.rollup(p, head),
            "commits": commits,
            "comments": [{"author": {"login": self.login}, "body": c} for c in p["comments"]],
        }

    def merge_state(self, p, head):
        """(mergeStateStatus, mergeable) of open PR `p` at `head`."""
        if p["merged"]:  # merged, GitHub not showing it yet
            return "CLEAN", "MERGEABLE"
        base = self.origin.sha(p["base"])
        if self.origin.conflicts(base, head):
            return "DIRTY", "CONFLICTING"
        if p["draft"]:
            return "DRAFT", "MERGEABLE"
        if self.strict and self.origin.behind(base, head):
            return "BEHIND", "MERGEABLE"
        if self.blocking(p, head) or p["head"].startswith(self.blocked or ("\0",)):
            return "BLOCKED", "MERGEABLE"
        return "CLEAN", "MERGEABLE"

    def checks(self, p, head):
        """{name: its run} of the checks GitHub shows now on `p`'s `head`."""
        seen = p["seen"].setdefault(head, p["reads"])
        found = {name: self.run_of(p, head, name, "push") for name in self.pushed}
        if p["reads"] - seen < self.lag.get("checks", 0):
            return found
        return {**found, **{name: self.run_of(p, head, name) for name in self.ci}}

    def run_of(self, p, head, name, event="pull_request"):
        """The workflow run of check `name` on `head` of PR `p`, which `event` started: on its
        first look, or for a push long enough before it to have finished."""
        if (head, name) not in self.runs:
            run = {"id": len(self.runs) + 1, "attempt": 0, "pr": p, "event": event}
            self.runs[(head, name)] = run
            self.start(run, name)
            if event == "push":
                run["at"] -= self.running
        return self.runs[(head, name)]

    def start(self, run, name):
        """A run of check `name` starts (again, for a re-run, a new attempt with jobs of its
        own): it fails while `red` still counts runs of it to fail."""
        run["attempt"] += 1
        run["at"] = run["pr"]["reads"]
        failing = self.red.get(name, 0) > 0
        self.red[name] = max(self.red.get(name, 0) - 1, 0)
        run["conclusion"] = "FAILURE" if failing else self.concludes.get(name, "SUCCESS")

    def status(self, run):
        """QUEUED, IN_PROGRESS, then COMPLETED, a read of its PR each."""
        took = run["pr"]["reads"] - run["at"]
        return "COMPLETED" if took >= self.running else ("QUEUED", "IN_PROGRESS")[min(took, 1)]

    def conclusion(self, run):
        return run["conclusion"] if self.status(run) == "COMPLETED" else None

    def rollup(self, p, head):
        return self.contexts(head) + [
            {
                "__typename": "CheckRun",
                "name": name,
                "workflowName": "CI",
                "status": self.status(run),
                "conclusion": self.conclusion(run),
                "detailsUrl": self.job_link(head, name),
            }
            for name, run in self.checks(p, head).items()
        ]

    def contexts(self, head):
        """The commit statuses on `head`, as the rollup shows them: set on its first look."""
        found = []
        for context, left in self.statuses.items():
            if (head, context) not in self.status_of:
                self.status_of[(head, context)] = "FAILURE" if left else "SUCCESS"
                self.statuses[context] = max(left - 1, 0)
            state = self.status_of[(head, context)]
            link = f"https://ci.example.com/{context}/{head[:7]}"
            found.append(
                {
                    "__typename": "StatusContext",
                    "context": context,
                    "state": state,
                    "targetUrl": link,
                }
            )
        return found

    def job_link(self, head, name):
        run = self.runs[(head, name)]
        job = run["id"] * 100 + run["attempt"]
        return f"https://github.com/{self.repo}/actions/runs/{run['id']}/job/{job}"

    def blocking(self, p, head):
        """The required checks that haven't passed on `head`."""
        runs = self.checks(p, head).items()
        passed = {k for k, run in runs if self.conclusion(run) == "SUCCESS"}
        return [c for c in self.required if c not in passed]

    def pr_list(self, args):
        state = flag(args, "--state", "open").upper()
        found = [
            {
                "url": self.url(p["number"]),
                "headRefName": p["head"],
                "state": self.pr_state(p),
                "isDraft": p["draft"],
                "headRefOid": self.head_of(p),
                "isCrossRepository": p["fork"],
            }
            for p in self.prs.values()
            if p["reads"] >= self.lag.get("pr", 0)
            and flag(args, "--head", p["head"]) == p["head"]
            and flag(args, "--base", p["base"]) == p["base"]
        ]
        found = [f for f in found if state in ("ALL", f["state"])]
        return pick(found[: int(flag(args, "--limit", 30))], args)

    def pr_edit(self, args):
        p = self.live_pr(args[2])
        p["body"] = flag(args, "--body", p["body"])
        name = flag(args, "--add-label")
        if name and name not in self.labels:
            raise GhError(f"'{name}' not found")
        if name and name not in p["labels"]:
            p["labels"].append(name)
        return self.url(p["number"])

    def pr_ready(self, args):
        """`gh pr ready PR`, or with --undo back to a draft."""
        self.live_pr(args[2])["draft"] = "--undo" in args
        return ""

    def pr_comment(self, args):
        self.live_pr(args[2])["comments"].append(flag(args, "--body"))
        return f"{self.url(self.live_pr(args[2])['number'])}#issuecomment-1"

    def pr_close(self, args):
        p = self.live_pr(args[2])
        if p["state"] == "OPEN":
            p["state"], p["closed"] = "CLOSED", self.origin.sha(p["head"])
        return ""

    def pr_merge(self, args):
        p = self.live_pr(args[2])
        if self.pr_state(p) == "MERGED":  # gh warns on stderr and exits 0
            return ""
        if p["merged"]:  # merged, gh still reading it open: GitHub's mutation refuses (assumed)
            raise GhError(ff.NOT_MERGEABLE)
        if p["state"] == "CLOSED":
            raise GhError(f"Pull request {self.repo}#{p['number']} is closed")
        head = self.origin.sha(p["head"])
        self.refuse(p, head)
        if flag(args, "--match-head-commit", head) != head:  # the mutation's own check
            raise GhError(ff.HEAD_MODIFIED)
        method = next(m for m in ("rebase", "squash", "merge") if f"--{m}" in args)
        commits = self.origin.commits(p["base"], head)
        self.origin.merge(p["base"], head, method, f"{p['title']} (#{p['number']})")
        p["merged"] = (head, commits)
        p["merged_at"] = p["reads"] + self.lag.get("merge", 0)
        if p["base"] == self.default:  # GitHub closes the issues the body says it closes
            for n in CLOSES.findall(p["body"] or ""):
                if int(n) in self.issues:
                    self.issues[int(n)]["state"] = "CLOSED"
        return ""

    def refuse(self, p, head):
        """gh reads the PR's merge state before it merges, and refuses a blocked, behind or
        dirty one itself (gh 2.103, pr merge's canMerge). The mutation's GraphQL refusals come
        only in the race after a clean look: fail() them."""
        why = ff.BLOCKED_REASONS.get(self.merge_state(p, head)[0])
        if why:
            raise GhError(ff.not_mergeable(self.repo, p["number"], why))

    def run_rerun(self, args):
        for (_, name), run in self.runs.items():
            if str(run["id"]) == args[2]:
                self.start(run, name)
        return ""


def behind_gh(test, world):
    """Until `test` ends, every `gh` command (nf.process, so the real nf.GitHub with its
    retries and rate-limit waits) goes to `world` instead of the network."""
    real = nf.process._exec

    def _exec(cmd, cwd, shell, env=None):
        if shell or cmd[0] != "gh":
            return real(cmd, cwd, shell, env)
        r = world.run(cmd[1:])
        if r.returncode == -signal.SIGINT:  # the night's stop killed it, as process._exec says
            raise nf.Stopped
        return r

    for name, value in (("_exec", _exec), ("stop_calls", world.unhang.set)):
        patch = mock.patch.object(nf.process, name, value)
        patch.start()
        test.addCleanup(patch.stop)
