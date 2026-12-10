"""Repo facts: GitHub's answers about the repo's CI and merges, read into what the night
goes by."""

import re
import threading

from ..core import MERGE_METHODS

__all__ = [
    "ACTIONS",
    "MergeMethods",
    "check_apps",
    "ci_workflow_files",
    "listed",
    "merge_methods",
    "pr_checks",
    "protection_checks",
    "ruleset_checks",
    "runs_going",
]

# a workflow run's status while CI on it hasn't finished (GitHub's `status`; done is
# "completed"). Not "waiting": a run held for an environment's approval (a deploy) may wait
# for days, and isn't CI.
RUN_GOING = frozenset({"queued", "in_progress", "pending", "requested"})


PER_PAGE = 100  # the most GitHub lists a page
MAX_PAGES = 10  # a list read no further: 1000 is more than any commit's runs or checks


def listed(path, key, github):
    """Every item under `key` that GitHub's list at API `path` (with its `?`) gives, page by
    page: a page shorter than PER_PAGE is the last."""
    out = []
    for page in range(1, MAX_PAGES + 1):
        answer = github.json("api", f"{path}per_page={PER_PAGE}&page={page}") or {}
        items = answer.get(key) or []
        out += items
        if len(items) < PER_PAGE:
            break
    return out


def ci_workflow_files(repo, github):
    """{file name: workflow name (None if not given)} for the repo's workflows that are files
    under .github/workflows/; their count is how many workflows count as CI.

    The API also lists GitHub's own (Dependabot updates, Pages, Copilot review), which never
    run a PR's checks, so they don't count as CI (#180).
    """
    folder = ".github/workflows/"
    return {
        w["path"][len(folder) :]: w.get("name")
        for w in listed(f"repos/{repo}/actions/workflows?", "workflows", github)
        if w.get("path", "").startswith(folder)
    }


def runs_going(repo, sha, github):
    """The workflow runs for commit `sha` that haven't finished (#362), as GitHub gives them
    (`id`, `name`, ...)."""
    runs = listed(f"repos/{repo}/actions/runs?head_sha={sha}&", "workflow_runs", github)
    return [r for r in runs if r["status"] in RUN_GOING]


def ruleset_checks(repo, base, github):
    """The checks the repo's rulesets require on branch `base`.

    GitHub refuses a merge without them, so a night waits for them even before they show.
    """
    rules = github.json("api", f"repos/{repo}/rules/branches/{base}") or []
    return sorted(
        {
            c["context"]
            for r in rules
            if r.get("type") == "required_status_checks"
            for c in r["parameters"]["required_status_checks"]
        }
    )


def protection_checks(repo, branch, github):
    """The checks classic branch protection requires on `branch`, which must exist.

    None known when GitHub answers 404 (no rule) or 403 (no rights to read it); a merge
    GitHub then refuses stops its ticket at once (#106).
    """
    try:
        data = github.json(
            "api", f"repos/{repo}/branches/{branch}/protection/required_status_checks"
        )
    except RuntimeError as e:
        if re.search(r"HTTP 40[34]|Not Found|Branch not (found|protected)", str(e)):
            return []
        raise
    data = data if isinstance(data, dict) else {}
    found = set(data.get("contexts") or [])
    found |= {c["context"] for c in data.get("checks") or [] if c.get("context")}
    return sorted(found)


ACTIONS = "github-actions"  # the app that runs GitHub Actions jobs


def check_apps(repo, ref, github):
    """{check name: the app that ran it} on commit `ref`.

    A check run's app slug, or "status" for a commit status, which no Actions job sets.
    """
    runs = listed(f"repos/{repo}/commits/{ref}/check-runs?", "check_runs", github)
    status = github.json("api", f"repos/{repo}/commits/{ref}/status?per_page=100") or {}
    out = {s["context"]: "status" for s in status.get("statuses") or [] if s.get("context")}
    for r in runs:
        out[r["name"]] = (r.get("app") or {}).get("slug")
    return out


# `gh repo view`'s field for each merge method
MERGE_ALLOWED = {
    "rebase": "rebaseMergeAllowed",
    "squash": "squashMergeAllowed",
    "merge": "mergeCommitAllowed",
}


def merge_methods(info):
    """The merge methods the repo allows (from `gh repo view`), in night-flow's order."""
    allowed = [m for m in MERGE_METHODS if info.get(MERGE_ALLOWED[m]) is not False]
    return allowed or list(MERGE_METHODS)


class MergeMethods:
    """The merge methods the repo allows, the first one in use: shared by every ticket, with
    its own lock, so two tickets refused at once drop a method only once."""

    def __init__(self, methods):
        self.methods, self.lock = list(methods), threading.Lock()

    def __getitem__(self, i):
        with self.lock:
            return self.methods[i]

    def __len__(self):
        with self.lock:
            return len(self.methods)

    def __eq__(self, other):
        with self.lock:
            return self.methods == list(other)

    __hash__ = None  # compared by its methods, so never a dict key

    def refused(self, method):
        """GitHub refused `method` here: the method to try now, or None if none is left."""
        with self.lock:
            if self.methods[0] == method:
                if len(self.methods) == 1:
                    return None
                self.methods.pop(0)
            return self.methods[0]


# a commit status's state -> its bucket; any other state is pending
STATUS_BUCKETS = {"SUCCESS": "pass", "FAILURE": "fail", "ERROR": "fail"}

# a completed check run's conclusion -> its bucket; any other conclusion is fail
CONCLUSION_BUCKETS = {
    "SUCCESS": "pass",
    "NEUTRAL": "pass",
    "SKIPPED": "pass",
    "CANCELLED": "cancel",
    "STALE": None,  # superseded, as gh pr checks treats it: pending
}


def pr_checks(rollup):
    """The checks in a PR's statusCheckRollup, like `gh pr checks`.

    Each is {name, bucket (pass, fail, cancel or pending), link, actions}. `actions`: a GitHub
    Actions check run, not an outside app's check or a status.
    """
    return [rollup_check(c) for c in rollup or []]


def ci_state(rollup):
    """A PR's CI in a word, from its statusCheckRollup: red, CI running, green or no CI."""
    buckets = {c["bucket"] for c in pr_checks(rollup)}
    if buckets & {"fail", "cancel"}:
        return "red"
    if "pending" in buckets:
        return "CI running"
    return "green" if buckets else "no CI"


def rollup_name(c):
    """A rollup entry's name: a check run's name or a commit status's context."""
    return c.get("name") or c.get("context")


def rollup_check(c):
    """One rollup entry as pr_checks gives it."""
    if c.get("__typename") == "StatusContext":  # a commit status, not an Actions check run
        bucket = STATUS_BUCKETS.get(c.get("state"))
        link, actions = c.get("targetUrl"), False
    else:
        done = c.get("status") == "COMPLETED"
        bucket = done and CONCLUSION_BUCKETS.get(c.get("conclusion"), "fail")
        link = c.get("detailsUrl")
        # an app's check (Codecov, Vercel) links to its own site, or nowhere; Actions links
        # to its run
        actions = bool(c.get("workflowName")) or "/actions/runs/" in (link or "")
    return {
        "name": rollup_name(c),
        "bucket": bucket or "pending",
        "link": link or "",
        "actions": actions,
    }
