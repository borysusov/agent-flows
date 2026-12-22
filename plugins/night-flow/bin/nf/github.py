"""Every GitHub read and write the night makes, as a verb, through the gateway's gh."""

import json
import re

TONIGHT = "night-flow:tonight"  # the night's label: prep adds it to the tickets it checked
SPEC = "spec"  # the label of a spec: the parent of tickets, never a ticket itself
STOPPED = "night-flow:stopped"  # the label a stopped ticket gets
LABELS = (TONIGHT, STOPPED)
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}  # comment authors with write access
MERGE_METHODS = ("rebase", "squash", "merge")  # the first one the repo allows merges
ALLOWED = {
    "rebase": "rebaseMergeAllowed",
    "squash": "squashMergeAllowed",
    "merge": "mergeCommitAllowed",
}
RED = {"failure", "timed_out", "startup_failure"}  # a check run's conclusion that failed
# a workflow run, or a check, that is over or that only a person's approval can start (a deploy to a
# protected environment): neither has anything more to say about the commit
SETTLED = ("completed", "waiting")
UNKNOWN_LOOKS, UNKNOWN_PAUSE = 30, 10  # looks, and seconds between two, at a PR GitHub works out
LOG_LINES = 300  # the lines of a failed job's log, from its end, the CI fix agent reads
RUN = re.compile(r"/actions/runs/(\d+)(?:/job/(\d+))?")  # an Actions check's run and job ids
NOTES = "## night-flow notes"  # the first line of prep's shared decisions, a comment on a spec
PARENT = re.compile(r"^## Parent\s+#(\d+)", re.M)  # a ticket's spec line, without GitHub's link
GONE = ("404", "410")  # the HTTP status of an issue this repo hasn't (any more)
ISSUE = "number,title,body,comments,parent"  # an issue, as its agents read it


# the last line of each comment and PR body, which the owner's own account posts
WROTE = "🤖 Written by night-flow, an AI agent workflow"


def signed(body):
    """`body` as night-flow posts it: its last line says night-flow wrote it."""
    return f"{body.rstrip()}\n\n{WROTE}"


class Gone(Exception):
    """GitHub answered that this repo has no such issue."""


def gone(out):
    """A check of `gh api --include`'s failed answer: raise Gone when its status says so."""
    status = out.split(" ", 2)[1] if out.startswith("HTTP/") and " " in out else ""
    if status in GONE:
        raise Gone()
    return False


def going(run):
    """Whether a workflow `run` is still queued or in progress."""
    return run["status"] not in SETTLED


def of_a_pr(run):
    """Whether a pull request started the workflow `run`, and it did anything: a skipped one can
    end before GitHub lists the others the same PR event starts."""
    return run.get("event") == "pull_request" and run.get("conclusion") != "skipped"


def is_notes(comment):
    return comment["body"].lstrip().startswith(NOTES)


def trusted(issue):
    """The comments of `issue` by people with write access (on a public repo anyone can
    comment)."""
    return [c for c in issue["comments"] if c.get("authorAssociation") in TRUSTED]


def text(issue):
    """`issue` as its agents read it: title, body and its trusted comments, but prep's notes,
    which go to notes.md, so a replaced one never sits next to the latest."""
    parts = [f"# #{issue['number']} {issue['title']}", "", issue["body"] or ""]
    for c in trusted(issue):
        if not is_notes(c):
            parts += ["", f"## Comment by {c['author']['login']}", "", c["body"]]
    return "\n".join(parts) + "\n"


def notes(issue):
    """Prep's shared decisions on the spec `issue`: its latest trusted notes comment, or ""."""
    found = [c["body"].strip() for c in trusted(issue) if is_notes(c)]
    return found[-1] + "\n" if found else ""


def spec_of(issue):
    """The number of the spec ticket `issue` belongs to: GitHub's parent, else the one its
    spec line names, else None."""
    if issue.get("parent"):
        return issue["parent"]["number"]
    found = PARENT.search(issue["body"] or "")
    return int(found.group(1)) if found else None


def open_blockers(issue, repo):
    """The open issues that block `issue` of `repo`, as #n, or owner/name#n in another repo."""
    still = [b for b in issue["blockedBy"]["nodes"] if b["state"] != "CLOSED"]
    refs = ["/".join(b["url"].split("/")[-4:-2]) + f"#{b['number']}" for b in still]
    return [ref[len(repo) :] if ref.startswith(f"{repo}#") else ref for ref in refs]


def in_order(issues, repo):
    """`issues` of `repo` by number, but each after the ones among them that block it. In a
    cycle some ticket comes before its blocker, and none of them can start anyway."""
    left, out = {i["number"]: i for i in sorted(issues, key=lambda i: i["number"])}, []

    def place(n):
        issue = left.pop(n, None)  # popped before its blockers, so a cycle ends here
        if issue:
            blockers = open_blockers(issue, repo)
            for b in [k for k in left if f"#{k}" in blockers]:
                place(b)
            out.append(issue)

    for n in list(left):
        place(n)
    return out


class GitHub:
    """The repo on GitHub as gh sees it, through `outside` (an nf.outside.Outside)."""

    def __init__(self, outside):
        self.outside = outside
        self.repo = None  # owner/name, once read

    def gh(self, *args, **how):
        """`gh args`, through the gateway; `how`: its check or look (nf.outside.Outside.call)."""
        return self.outside.call("gh", args, **how)

    def json(self, *args):
        return json.loads(self.gh(*args) or "null")

    def signed_in(self):
        """Raise Stop with gh's words when gh isn't signed in: a check, so no retries."""
        self.gh("auth", "status", check=True)

    def view(self, which=None):
        """`gh repo view` of gh's own repo, or of `which` (a remote URL): name, default branch
        and the merge methods it allows."""
        fields = "nameWithOwner,defaultBranchRef," + ",".join(ALLOWED.values())
        return self.json("repo", "view", *([which] if which else []), "--json", fields)

    def merge_method(self, info):
        allowed = [m for m in MERGE_METHODS if info.get(ALLOWED[m]) is not False]
        return (allowed or ["merge"])[0]

    def red_checks(self, ref):
        """The check runs and commit statuses that failed on commit `ref`, as `name (how)`."""
        runs = self.json("api", f"repos/{self.repo}/commits/{ref}/check-runs?per_page=100")
        status = self.json("api", f"repos/{self.repo}/commits/{ref}/status?per_page=100")
        red = [
            f"{r['name']} ({r['conclusion']})"
            for r in (runs or {}).get("check_runs") or []
            if r.get("conclusion") in RED
        ]
        return red + [
            f"{s['context']} ({s['state']})"
            for s in (status or {}).get("statuses") or []
            if s.get("state") in ("failure", "error")
        ]

    def label_names(self):
        """The name of every label of the repo, however many pages of them GitHub has."""
        labels = f"repos/{self.repo}/labels?per_page=100"
        return self.gh("api", labels, "--paginate", "--jq", ".[].name").splitlines()

    def queue(self):
        """Tonight's tickets, the open issues with the night's label, in_order."""
        found = self.json(
            "issue", "list", "--label", TONIGHT, "--state", "open",
            "--json", "number,title,blockedBy", "--limit", "200",
        )  # fmt: skip
        return in_order(found, self.repo)

    def login(self):
        """The signed-in user's login."""
        return self.gh("api", "user", "--jq", ".login").strip()

    def ticket_facts(self, n):
        """Issue `n` as the night reads it before it starts the ticket: state, labels,
        assignees, its blockers (number and state) and how many sub-issues it has."""
        return self.json(
            "issue", "view", n, "--json", "state,labels,assignees,blockedBy,subIssuesSummary"
        )

    def issue(self, n):
        """Issue `n` with its comments and parent, as text() and spec_of() read it."""
        return self.json("issue", "view", n, "--json", ISSUE)

    def spec(self, n):
        """Issue `n`, a spec, or None when GitHub says this repo has no issue `n`: the agent
        then has no spec.md, and its skill says what to answer."""
        try:
            self.gh("api", f"repos/{self.repo}/issues/{n}", "--include", check=gone)
        except Gone:
            return None
        return self.issue(n)

    def spec_files(self, issues):
        """spec.md and notes.md of the specs the tickets `issues` belong to, each spec once:
        {name: text}, without a file there is no text for."""
        found = [self.spec(k) for k in sorted({spec_of(i) for i in issues} - {None})]
        specs = [s for s in found if s]
        said = [(s["number"], notes(s)) for s in specs]
        files = {
            "spec.md": "\n".join(map(text, specs)),
            "notes.md": "\n".join(f"# The notes of spec #{k}\n\n{x}" for k, x in said if x),
        }
        return {name: x for name, x in files.items() if x}

    def open_pr(self, head, base):
        """The URL of the open PR from `head` into `base`, or "" when there is none."""
        found = self.json(
            "pr", "list", "--head", head, "--base", base, "--state", "open",
            "--json", "url", "--limit", "1",
        )  # fmt: skip
        return found[0]["url"] if found else ""

    def prs(self, head, base=""):
        """Every PR from this repo's branch `head` into `base` (into any, without it), newest
        first: its URL, state, head commit and whether it is a draft."""
        into = ["--base", base] if base else []
        found = self.json(
            "pr", "list", "--head", head, *into, "--state", "all",
            "--json", "url,state,isDraft,headRefOid,isCrossRepository", "--limit", "50",
        )  # fmt: skip
        return [p for p in found if not p["isCrossRepository"]]

    def find_or_open_pr(self, head, base, title, body, draft=False):
        """The URL of the open PR from `head` into `base`: the one there is, else a new one, a
        draft with `draft`."""
        found = self.open_pr(head, base)
        if found:
            return found
        args = ("pr", "create", "--head", head, "--base", base, "--title", title)
        args += ("--body", signed(body), *(["--draft"] if draft else []))
        return self.gh(*args, look=lambda: self.open_pr(head, base) or None).strip()

    def edit_body(self, pr, body):
        """`pr`'s description, now `body`: sending it twice gives the same PR."""
        self.gh("pr", "edit", pr, "--body", signed(body))

    def mark_stopped(self, n, pr, words, night):
        """Ticket `n` stopped with `words` in the night of branch `night`: its open PR `pr`, if
        any, back to a draft with the words as a comment and the stopped label; issue `n` the
        label, and the comment when there is no PR. Marking it again changes nothing."""
        said = f"night-flow stopped this ticket in `{night}`:\n\n{words}"
        if pr:
            self.gh("pr", "ready", pr, "--undo")
            self.comment("pr", pr, said)
            self.gh("pr", "edit", pr, "--add-label", STOPPED)
        else:
            self.comment("issue", n, said)
        self.gh("issue", "edit", n, "--add-label", STOPPED)

    def not_stopped(self, n):
        """Take the stopped label off issue `n`, which starts again."""
        self.gh("issue", "edit", n, "--remove-label", STOPPED)

    def replaced(self, n, prs, words):
        """Say `words` once on each of ticket `n`'s old `prs`, then close it if it is open; on
        its issue when there is none."""
        for pr in prs:
            self.comment("pr", pr["url"], words)
            if pr["state"] == "OPEN":
                self.gh("pr", "close", pr["url"])
        if not prs:
            self.comment("issue", n, words)

    def not_tonight(self, n):
        """Take the night's label off issue `n`: one that has none stays as it is."""
        self.gh("issue", "edit", n, "--remove-label", TONIGHT)

    def comment(self, kind, ref, body):
        """Comment `body` on `kind` ("issue" or "pr") `ref` once: one already there, from before
        a cut-off or a call that landed and errored, isn't sent again. A label added twice is one
        label."""
        look = lambda: "" if self.has_comment(kind, ref, body) else None  # noqa: E731
        if look() is None:
            self.gh(kind, "comment", ref, "--body", signed(body), look=look)

    def has_comment(self, kind, ref, body):
        """Whether `kind` ("issue" or "pr") `ref` has the comment `body`."""
        found = self.json(kind, "view", ref, "--json", "comments")["comments"]
        return any(c.get("body") == signed(body) for c in found)

    def pr_state(self, pr):
        fields = "state,headRefOid,mergeStateStatus,statusCheckRollup"
        return self.json("pr", "view", pr, "--json", fields)

    def settled(self, pr):
        """`pr`'s state once GitHub has worked out whether it can merge, which it does anew each
        time a branch of it moves; as it is after UNKNOWN_LOOKS."""
        for _ in range(UNKNOWN_LOOKS):
            view = self.pr_state(pr)
            if view.get("state") != "OPEN" or view.get("mergeStateStatus") != "UNKNOWN":
                break
            self.outside.sleep(UNKNOWN_PAUSE)
        return view

    def runs(self, sha):
        """The workflow runs on commit `sha`, whatever started them."""
        runs = self.json("api", f"repos/{self.repo}/actions/runs?head_sha={sha}&per_page=100")
        return (runs or {}).get("workflow_runs") or []

    def rerun(self, checks):
        """Re-run the failed jobs of the Actions runs of `checks`; return the links of the
        checks re-run (a commit status or another app's check has no run to re-run)."""
        links = {c["detailsUrl"] for c in checks if RUN.search(c.get("detailsUrl") or "")}
        for run in sorted({RUN.search(link).group(1) for link in links}):
            self.gh("run", "rerun", run, "--failed")
        return links

    def failed_log(self, check):
        """The end of the failed log of `check`, or "" for one with no Actions run (a commit
        status, another app's check)."""
        found = RUN.search(check.get("detailsUrl") or "")
        if not found:
            return ""
        run, job = found.groups()
        out = self.gh("run", "view", *(["--job", job] if job else [run]), "--log-failed")
        return "\n".join(out.splitlines()[-LOG_LINES:])

    def merge(self, pr, sha, method):
        """Merge `pr` only if its head is still `sha`. A failure after which GitHub shows the
        PR open and clean at `sha` is tried again under the one failure rule; any other is
        GitHub's answer, and the caller reads the PR to tell a merge that landed and errored."""

        def refused(_):
            view = self.settled(pr)
            facts = (view.get("state"), view.get("mergeStateStatus"), view.get("headRefOid"))
            return facts != ("OPEN", "CLEAN", sha)

        def look():
            return "" if self.pr_state(pr).get("state") == "MERGED" else None

        args = ("pr", "merge", pr, "--match-head-commit", sha, f"--{method}")
        self.gh(*args, check=refused, look=look)
