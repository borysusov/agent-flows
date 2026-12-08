"""The GitHub transport: every `gh` call, its rate-limit waits and retries, and the repo facts a night reads once."""

import contextlib
import datetime
import json
import re

from . import process
from .core import LIMIT_WAITS, MERGE_METHODS, RATE_LIMITED, SECONDARY_WAIT
from .kinds import StopKind
from .process import failed, retrying
from .stops import NightStop, Reason


class GitHub:
    """GitHub through `gh`, for one caller: a rate-limit wait or a retry is one line to `log`, a
    wait is bounded by `too_late` (why it would end the night, or None) and shown by `waiting`
    (a context manager). A night has its own, with its log, deadline and live view; outside a
    night, GitHub() prints. Tests use the in-memory one in fakes.py."""

    def __init__(self, log=None, too_late=None, waiting=None):
        self.log = log or (lambda msg: print(msg, flush=True))
        self.too_late = too_late or (lambda at: None)
        self.waiting = waiting or (lambda text: contextlib.nullcontext())

    def gh(self, *args, retry=True):
        """Run gh; return its output. A rate limit is waited out with one log line, for any
        command: GitHub refused it, so nothing happened. A network error or a GitHub 5xx gets
        GH_TRIES tries, only with `retry`: a comment or a new PR that may have gone through is
        not sent twice. Throws like run() otherwise (a NetworkError when the network is why), or
        NightStop if the limit resets too late."""
        waits = 0
        what = " ".join(map(str, ("gh", *args[:2])))

        def attempt():
            return process.try_run("gh", *args)

        while True:
            r = retrying(attempt, what, self.log) if retry else attempt()
            if not r.returncode:
                return r.stdout.strip()
            err = (r.stderr or r.stdout).strip()
            if not (RATE_LIMITED.search(err) and waits < LIMIT_WAITS):
                raise failed(("gh", *args), err)
            waits += 1
            self._wait_out(err)

    def _wait_out(self, err):
        """Wait until the rate limit named in `err` resets, or stop the night if that's too late."""
        seconds = limit_wait(err, self)
        until = process.now() + datetime.timedelta(seconds=seconds)
        late = self.too_late(until)
        if late:
            raise NightStop(
                Reason(StopKind.GITHUB, f"GitHub rate limit, resets at {until:%H:%M}{late}")
            )
        wait = f"GitHub rate limit, retrying at {until:%H:%M}"
        self.log(wait)
        with self.waiting(wait):
            process.pause(seconds)

    def json(self, *args):
        return json.loads(self.gh(*args) or "null")

    def rate_limit(self):
        """`gh api rate_limit`'s answer, read once: no retry and no rate-limit wait, since it
        runs inside one. A failed read raises RuntimeError."""
        r = process.try_run("gh", "api", "rate_limit")
        if r.returncode:
            raise failed(("gh", "api", "rate_limit"), (r.stderr or r.stdout).strip())
        return json.loads(r.stdout or "null")

    def quiet(self, *args, retry=True):
        """gh() that never throws, for a comment or a label on the way out: its output, or ""."""
        try:
            return self.gh(*args, retry=retry)
        except RuntimeError as e:
            self.log(str(e))
            return ""


def ci_workflows(repo, github):
    """How many of the repo's workflows are files under .github/workflows/. The API also lists
    GitHub's own (Dependabot updates, Pages, Copilot review), which never run a PR's checks, so
    they don't count as CI (#180)."""
    listed = github.json("api", f"repos/{repo}/actions/workflows?per_page=100") or {}
    return sum(
        w.get("path", "").startswith(".github/workflows/") for w in listed.get("workflows", [])
    )


def ruleset_checks(repo, base, github):
    """The checks the repo's rulesets require on branch `base`. GitHub refuses a merge without
    them, so a night waits for them even before they show on a PR."""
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
    """The checks classic branch protection (Settings → Branches) requires on `branch`, which
    must exist. GitHub answers 404 when no rule protects it, 403 to a user who can't read the
    rules: none known then, and a merge GitHub refuses stops its ticket at once (#106)."""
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
    """{check name: the app that ran it} on commit `ref`: a check run's app slug, or "status"
    for a commit status, which no GitHub Actions job sets."""
    runs = github.json("api", f"repos/{repo}/commits/{ref}/check-runs?per_page=100") or {}
    status = github.json("api", f"repos/{repo}/commits/{ref}/status?per_page=100") or {}
    out = {s["context"]: "status" for s in status.get("statuses") or [] if s.get("context")}
    for r in runs.get("check_runs") or []:
        out[r["name"]] = (r.get("app") or {}).get("slug")
    return out


def merge_methods(info):
    """The merge methods the repo allows (REPO_FIELDS of `gh repo view`), in night-flow's order."""
    keys = {
        "rebase": "rebaseMergeAllowed",
        "squash": "squashMergeAllowed",
        "merge": "mergeCommitAllowed",
    }
    allowed = [m for m in MERGE_METHODS if info.get(keys[m]) is not False]
    return allowed or list(MERGE_METHODS)


def limit_wait(err, github):
    """Seconds to wait out the rate limit named in the gh error `err`: until it resets and 5
    more, or SECONDARY_WAIT for a secondary limit or a reset `github` can't tell."""
    at = github_reset(err, github)
    return SECONDARY_WAIT if at is None else max((at - process.now()).total_seconds(), 0) + 5


def github_reset(err, github):
    """When the rate limit named in a gh error resets (local time), asked of `github`, or None
    for a secondary limit, which has none. `gh api rate_limit` does not count against the
    limit. None too for an answer it can't read: the wait is then SECONDARY_WAIT."""
    key = "graphql" if "graphql" in err.lower() else "core"
    try:
        res = github.rate_limit()["resources"]
        spent = {k: v["reset"] for k, v in res.items() if v.get("remaining") == 0}
        reset = spent.get(key) or max(spent.values(), default=None)
        return datetime.datetime.fromtimestamp(reset) if reset else None
    except (
        RuntimeError,
        LookupError,
        AttributeError,
        TypeError,
        ValueError,
        OverflowError,
        OSError,
    ):
        return None  # OverflowError, OSError: a reset fromtimestamp can't place


def pr_checks(rollup, only=None):
    """The checks in a PR's statusCheckRollup (its head commit's), like `gh pr checks`:
    [{name, bucket (pass, fail, cancel or pending), link, actions}]. `only`: just these names.
    `actions`: a GitHub Actions check run, not an outside app's check or a commit status."""
    out = []
    for c in rollup or []:
        name = c.get("name") or c.get("context")
        if only is not None and name not in only:
            continue
        if c.get("__typename") == "StatusContext":  # a commit status, not an Actions check run
            bucket = {"SUCCESS": "pass", "FAILURE": "fail", "ERROR": "fail"}.get(c.get("state"))
            link, actions = c.get("targetUrl"), False
        else:
            bucket = c.get("status") == "COMPLETED" and {
                "SUCCESS": "pass",
                "NEUTRAL": "pass",
                "SKIPPED": "pass",
                "CANCELLED": "cancel",
                "STALE": None,  # superseded, as gh pr checks treats it: pending
            }.get(c.get("conclusion"), "fail")
            link = c.get("detailsUrl")
            # an app's check (Codecov, Vercel) links to its own site; Actions links to its run
            actions = bool(c.get("workflowName")) or not link or "/actions/runs/" in link
        out.append(
            {"name": name, "bucket": bucket or "pending", "link": link or "", "actions": actions}
        )
    return out
