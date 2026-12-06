"""The GitHub transport: every `gh` call, its rate-limit waits and retries, and the repo facts a night reads once."""

import contextlib
import datetime
import json
import re

from .core import (
    GH_BACKOFF,
    GH_TRIES,
    LIMIT_WAITS,
    MERGE_METHODS,
    RATE_LIMITED,
    SECONDARY_WAIT,
    TRANSIENT,
    NightStop,
    now,
    pause,
    try_run,
)
from .kinds import Reason


class GitHub:
    """How gh runs for one caller: a rate-limit wait or a retry is one line to `log`, a wait is
    bounded by `too_late` (why it would end the night, or None) and shown by `waiting` (a
    context manager). A night has its own, with its log, deadline and live view; outside a
    night, PLAIN prints."""

    def __init__(self, log=None, too_late=None, waiting=None):
        self.log = log or (lambda msg: print(msg, flush=True))
        self.too_late = too_late or (lambda at: None)
        self.waiting = waiting or (lambda text: contextlib.nullcontext())

    def gh(self, *args, retry=True):
        return gh(*args, retry=retry, github=self)

    def json(self, *args):
        return gh_json(*args, github=self)

    def quiet(self, *args, retry=True):
        return gh_quiet(*args, retry=retry, github=self)


PLAIN = GitHub()  # gh outside a night: a wait is printed, never too late


def ci_workflows(repo, github=PLAIN):
    """How many of the repo's workflows are files under .github/workflows/. The API also lists
    GitHub's own (Dependabot updates, Pages, Copilot review), which never run a PR's checks, so
    they don't count as CI (#180)."""
    listed = github.json("api", f"repos/{repo}/actions/workflows?per_page=100") or {}
    return sum(
        w.get("path", "").startswith(".github/workflows/") for w in listed.get("workflows", [])
    )


def ruleset_checks(repo, base, github=PLAIN):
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


def protection_checks(repo, branch, github=PLAIN):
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


def merge_methods(info):
    """The merge methods the repo allows (REPO_FIELDS of `gh repo view`), in night-flow's order."""
    keys = {
        "rebase": "rebaseMergeAllowed",
        "squash": "squashMergeAllowed",
        "merge": "mergeCommitAllowed",
    }
    allowed = [m for m in MERGE_METHODS if info.get(keys[m]) is not False]
    return allowed or list(MERGE_METHODS)


def github_reset(err):
    """When the rate limit named in a gh error resets (local time), or None for a secondary
    limit, which has none. `gh api rate_limit` does not count against the limit."""
    try:
        res = json.loads(try_run("gh", "api", "rate_limit").stdout)["resources"]
    except (ValueError, KeyError, TypeError):
        return None
    spent = {k: v["reset"] for k, v in res.items() if v.get("remaining") == 0}
    key = "graphql" if "graphql" in err.lower() else "core"
    reset = spent.get(key) or max(spent.values(), default=None)
    return datetime.datetime.fromtimestamp(reset) if reset else None


def gh(*args, retry=True, github=PLAIN):
    """Run gh; return its output. A rate limit is waited out with one log line, for any command:
    GitHub refused it, so nothing happened. A network error or a GitHub 5xx gets GH_TRIES tries,
    only with `retry`: a comment or a new PR that may have gone through is not sent twice.
    Throws like run() otherwise, or NightStop if the limit resets too late."""
    tries = waits = 0
    while True:
        r = try_run("gh", *args)
        if not r.returncode:
            return r.stdout.strip()
        err = (r.stderr or r.stdout).strip()
        if RATE_LIMITED.search(err) and waits < LIMIT_WAITS:
            waits += 1
            at = github_reset(err)
            seconds = SECONDARY_WAIT if at is None else max((at - now()).total_seconds(), 0) + 5
            until = now() + datetime.timedelta(seconds=seconds)
            late = github.too_late(until)
            if late:
                raise NightStop(
                    Reason("github", f"GitHub rate limit, resets at {until:%H:%M}{late}")
                )
            wait = f"GitHub rate limit, retrying at {until:%H:%M}"
            github.log(wait)
            with github.waiting(wait):
                pause(seconds)
            continue
        tries += 1
        if retry and TRANSIENT.search(err) and tries < GH_TRIES:
            seconds = GH_BACKOFF * 2 ** (tries - 1)
            github.log(f"gh {args[0]} {args[1]} failed ({err[-120:]}), trying again in {seconds} s")
            pause(seconds)
            continue
        raise RuntimeError(f"gh {' '.join(map(str, args))} failed: {err[-500:]}")


def gh_json(*args, github=PLAIN):
    return json.loads(gh(*args, github=github) or "null")


def gh_quiet(*args, retry=True, github=PLAIN):
    """gh() that never throws, for a comment or a label on the way out: its output, or ""."""
    try:
        return gh(*args, retry=retry, github=github)
    except RuntimeError as e:
        github.log(str(e))
        return ""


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
