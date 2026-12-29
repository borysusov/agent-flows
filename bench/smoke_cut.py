"""Cut the smoke's first night off mid-ticket, at an event of the night, and protect its branch."""

import json
import signal
import subprocess
import sys
import time

import setup
from smoke_paths import NotRun, in_order, nf_events, nights, of

LOOK = 1  # seconds between two looks at the night's events
# GitHub refuses a merge into the night branch while the PR has an open review thread
RULE = {
    "type": "pull_request",
    "parameters": {
        "required_approving_review_count": 0,
        "dismiss_stale_reviews_on_push": False,
        "require_code_owner_review": False,
        "require_last_push_approval": False,
        "required_review_thread_resolution": True,
    },
}


def event(folders, ticket, name):
    """The latest of the nights in `folders`' first event `name` of `ticket`, or None."""
    try:
        return in_order(of(nf_events.read(folders[-1]), ticket), name)[0] if folders else None
    except (NotRun, ValueError):  # ValueError: a line the night is still writing
        return None


def protect(repo, branch):
    """A ruleset on `branch` alone that refuses a merge with an open review thread."""
    ruleset = {
        "name": "every review thread resolved",
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": [f"refs/heads/{branch}"], "exclude": []}},
        "rules": [RULE],
    }
    setup.api(f"repos/{repo}/rulesets", "-X", "POST", "--input", "-", input=json.dumps(ruleset))
    print(f"added a ruleset to {branch}: a merge waits for every review thread to be resolved")


def run_until(repo, n, night_flow):
    """Start a night of `repo` with `night_flow`, and stop it as Ctrl+C does once ticket `n`'s PR
    is open, before its CI can end."""
    night = subprocess.Popen(  # noqa: S603  (this checkout's own night-flow)
        [str(night_flow), "start"],
        cwd=setup.CLONES / repo.split("/")[1],
        # started as `... &` without job control, it would inherit an ignored SIGINT
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),  # noqa: PLW1509  (no threads)
    )
    try:
        while night.poll() is None:
            if event(nights(repo), n, "PR opened"):
                night.send_signal(signal.SIGINT)
                break
            time.sleep(LOOK)
    finally:  # also on this command's own Ctrl+C, which the night got from the terminal too
        night.wait()


def cut(repo, n, night_flow):
    """Run the first night of `repo` until ticket `n`'s PR is open, cut it off there, then
    protect its branch. After a night that was cut there already, only protect it."""
    if not (setup.CLONES / repo.split("/")[1]).is_dir():
        sys.exit(f"no clone of {repo} in {setup.CLONES}: run the commands in their order")
    if not nights(repo):
        run_until(repo, n, night_flow)
    found = nights(repo)
    if len(found) != 1 or not event(found, n, "PR opened") or event(found, "night", "ended"):
        sys.exit(f"the night wasn't cut off while #{n} was in CI: {found[-1:] or 'no night'}")
    protect(repo, event(found, "night", "opened")["branch"])
    print(f"cut the night off while #{n} was in CI. Next: resume it")
