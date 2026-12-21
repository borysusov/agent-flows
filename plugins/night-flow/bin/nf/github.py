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
LOG_LINES = 300  # the lines of a failed job's log, from its end, the CI fix agent reads
RUN = re.compile(r"/actions/runs/(\d+)(?:/job/(\d+))?")  # an Actions check's run and job ids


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
        return [x["name"] for x in self.json("label", "list", "--json", "name", "--limit", "200")]

    def queue(self):
        """Tonight's tickets, by number: open issues with the night's label."""
        found = self.json(
            "issue", "list", "--label", TONIGHT, "--state", "open",
            "--json", "number,title", "--limit", "200",
        )  # fmt: skip
        return sorted(found, key=lambda i: i["number"])

    def login(self):
        """The signed-in user's login."""
        return self.gh("api", "user", "--jq", ".login").strip()

    def ticket_facts(self, n):
        """Issue `n` as the night reads it before it starts the ticket: state, labels,
        assignees, its blockers (number and state) and how many sub-issues it has."""
        return self.json(
            "issue", "view", n, "--json", "state,labels,assignees,blockedBy,subIssuesSummary"
        )

    def ticket_text(self, n):
        """Issue `n` as its agents read it: title, body and the comments of people with write
        access only (on a public repo anyone can comment)."""
        i = self.json("issue", "view", n, "--json", "number,title,body,comments")
        parts = [f"# #{i['number']} {i['title']}", "", i["body"] or ""]
        for c in i["comments"]:
            if c.get("authorAssociation") in TRUSTED:
                parts += ["", f"## Comment by {c['author']['login']}", "", c["body"]]
        return "\n".join(parts) + "\n"

    def open_pr(self, head, base):
        """The URL of the open PR from `head` into `base`, or "" when there is none."""
        found = self.json(
            "pr", "list", "--head", head, "--base", base, "--state", "open",
            "--json", "url", "--limit", "1",
        )  # fmt: skip
        return found[0]["url"] if found else ""

    def prs(self, head, base):
        """Every PR from `head` into `base`, newest first: its URL, state and whether it is a
        draft."""
        return self.json(
            "pr", "list", "--head", head, "--base", base, "--state", "all",
            "--json", "url,state,isDraft", "--limit", "20",
        )  # fmt: skip

    def find_or_open_pr(self, head, base, title, body, draft=False):
        """The URL of the open PR from `head` into `base`: the one there is, else a new one, a
        draft with `draft`."""
        found = self.open_pr(head, base)
        if found:
            return found
        args = ("pr", "create", "--head", head, "--base", base, "--title", title, "--body", body)
        args += ("--draft",) if draft else ()
        return self.gh(*args, look=lambda: self.open_pr(head, base) or None).strip()

    def edit_body(self, pr, body):
        """`pr`'s description, now `body`: sending it twice gives the same PR."""
        self.gh("pr", "edit", pr, "--body", body)

    def mark_stopped(self, n, pr, words):
        """Ticket `n` stopped with `words`: its open PR `pr`, if any, back to a draft with the
        words as a comment and the stopped label; issue `n` the label, and the comment when
        there is no PR."""
        said = f"night-flow stopped this ticket:\n\n{words}"
        if pr:
            self.gh("pr", "ready", pr, "--undo")
            self.comment("pr", pr, said)
            self.gh("pr", "edit", pr, "--add-label", STOPPED)
        else:
            self.comment("issue", n, said)
        self.gh("issue", "edit", n, "--add-label", STOPPED)

    def comment(self, kind, ref, body):
        """Comment `body` on `kind` ("issue" or "pr") `ref` once: one that landed and errored
        is found among its comments, not sent again. A label added twice is one label."""

        def look():
            found = self.json(kind, "view", ref, "--json", "comments")["comments"]
            return "" if any(c.get("body") == body for c in found) else None

        self.gh(kind, "comment", ref, "--body", body, look=look)

    def pr_state(self, pr):
        fields = "state,headRefOid,mergeStateStatus,statusCheckRollup"
        return self.json("pr", "view", pr, "--json", fields)

    def runs_going(self, sha):
        """The workflow runs on commit `sha` still queued or in progress."""
        runs = self.json("api", f"repos/{self.repo}/actions/runs?head_sha={sha}&per_page=100")
        return [r for r in (runs or {}).get("workflow_runs") or [] if r["status"] != "completed"]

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
            view = self.pr_state(pr)
            facts = (view.get("state"), view.get("mergeStateStatus"), view.get("headRefOid"))
            return facts != ("OPEN", "CLEAN", sha)

        def look():
            return "" if self.pr_state(pr).get("state") == "MERGED" else None

        args = ("pr", "merge", pr, "--match-head-commit", sha, f"--{method}")
        self.gh(*args, check=refused, look=look)
