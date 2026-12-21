"""The night: its five start checks, its open (night branch and start tag), tonight's queue
one ticket at a time, and its report."""

import collections
import json

from . import report, ticket
from .events import Events
from .github import LABELS, SPEC, TONIGHT, GitHub
from .outside import Stop
from .repo import Repo

# what every step of the night works through: the gateway, GitHub, the repo, the events, the
# night folder, the night branch and the merge method
Night = collections.namedtuple("Night", "outside github repo events folder branch method")

START_TAG = "night-start-"  # the tag at the commit the night started from
INTERRUPTED = 130  # the exit code of a night stopped by Ctrl+C, as a shell gives one


def claude_signed_in(outside):
    status = json.loads(outside.call("claude", ["auth", "status"], check=True) or "{}")
    if not status.get("loggedIn"):
        raise Stop("claude isn't signed in (`claude auth status`): run `claude auth login`")


def start_checks(outside, github, repo):
    """The five facts a night needs before any agent runs: gh and claude signed in, origin is
    gh's repo, the default branch isn't already red, the night's labels exist. Raise Stop with
    the first that fails; return gh's view of the repo."""
    github.signed_in()
    claude_signed_in(outside)
    info = github.view()
    github.repo = info["nameWithOwner"]
    origin = github.view(repo.origin_url())["nameWithOwner"]
    if origin.lower() != github.repo.lower():
        raise Stop(f"origin is {origin}, but gh opens PRs in {github.repo}")
    default = info["defaultBranchRef"]["name"]
    red = github.red_checks(default)
    if red:
        raise Stop(f"{default} is already red on its latest commit: {', '.join(red)}")
    missing = [x for x in LABELS if x not in github.label_names()]
    if missing:
        missing = ", ".join(missing)
        raise Stop(f"the night's labels are missing: {missing}; /night-flow:prep adds them")
    return info


def open_night(github, repo, info, where):
    """Create the night branch and its start tag from the default branch's head, under the
    first id from the date `where` gives (date, home) that origin has no night branch for."""
    date, home = where
    sha = repo.fetch(info["defaultBranchRef"]["name"])
    night_id, k = date, 1
    while repo.on_origin(f"night/{night_id}"):
        k += 1
        night_id = f"{date}-{k}"
    folder = home / ".night-flow" / github.repo.replace("/", "-") / f"v2-{night_id}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder, night_id, sha


def not_ready(night, n):
    """Why ticket `n` can't start, from plain GitHub facts, or "" when it can."""
    i = night.github.ticket_facts(n)
    labels = [x["name"] for x in i["labels"]]
    others = [a["login"] for a in i["assignees"] if a["login"] != night.github.login()]
    blockers = [b["number"] for b in i["blockedBy"]["nodes"] if b["state"] != "CLOSED"]
    if i["state"] != "OPEN":
        return "closed"
    if TONIGHT not in labels:
        return f"no longer labelled {TONIGHT}"
    if SPEC in labels or (i["subIssuesSummary"] or {}).get("total"):
        return "a spec (the spec label or sub-issues), not a ticket"
    if blockers:
        return "blocked by " + ", ".join(f"#{b}" for b in blockers)
    if others:
        return "assigned to " + ", ".join(others)
    if night.repo.on_origin(ticket.branch(n)):
        return f"{ticket.branch(n)} is on origin from an earlier run"
    return ""


def run_ticket(night, issue):
    """Start ticket `issue` if GitHub's facts let it; return None when it didn't start, ""
    when it merged, else its stop words. A stop marks its PR, or its issue, stopped."""
    n = issue["number"]
    try:
        why = not_ready(night, n)
        if why:
            night.events.log(n, "not started", why=why)
            return None
        night.events.log(n, "started")
        ticket.build(night, issue)
    except Stop as e:
        night.events.log(n, "stopped", words=e.words)
        mark_stopped(night, n, e.words)
        return e.words
    return ""


def mark_stopped(night, n, words):
    """Mark ticket `n` stopped with `words` on GitHub: its open PR, or its issue. When GitHub
    won't take that either, the event says so and the night goes on: the stop words, not the
    marking's, are what the same-words rule compares."""
    try:
        pr = night.github.open_pr(ticket.branch(n), night.branch)
        night.github.mark_stopped(n, pr, words)
    except Stop as e:
        night.events.log(n, "not marked", words=e.words)


def run_queue(night, queue):
    """Tonight's tickets `queue` (fixed when the night started), one at a time in queue order.
    Return whether every ticket that started merged. The same stop words on two tickets in a
    row raise Stop: the night stops."""
    for issue in queue:
        night.events.log(issue["number"], "queued", title=issue["title"])
    ran = []  # each started ticket's stop words, "" for one that merged
    for issue in queue:
        words = run_ticket(night, issue)
        if words is None:
            continue
        if words and ran and ran[-1] == words:
            raise Stop(f"two tickets in a row stopped with: {words}")
        ran.append(words)
    return not any(ran)


def start(outside, top, home, date, say=print):
    """Run a night of the repo checked out at `top`, its folder under `home`, named from
    `date`: the start checks, the open, tonight's queue, the report. Return the exit code: 0
    when every ticket that started merged and the night didn't stop. Each wait of the one
    failure rule is an event."""
    github, repo = GitHub(outside), Repo(outside, top)
    try:
        info = start_checks(outside, github, repo)
        folder, night_id, sha = open_night(github, repo, info, (date, home))
    except Stop as e:
        say(f"night-flow can't start the night: {e.words}")
        return 1
    events = Events(folder, say)
    outside.waiting = lambda words, seconds: events.log(
        "night", "waiting", seconds=seconds, words=words
    )
    branch = f"night/{night_id}"
    night = Night(outside, github, repo, events, folder, branch, github.merge_method(info))
    merged = True
    try:
        repo.open_night(branch, f"{START_TAG}{night_id}", sha)
        events.log("night", "opened", branch=branch, repo=github.repo, start=sha[:7])
        merged = run_queue(night, github.queue())
    except Stop as e:
        events.log("night", "stopped", words=e.words)
        merged = False
    except KeyboardInterrupt:  # GitHub keeps what landed; nothing more is sent
        events.log("night", "stopped", words="Ctrl+C")
        report.write(folder)
        say(f"report: {folder / report.REPORT}")
        return INTERRUPTED
    report.write(folder)
    say(f"report: {folder / report.REPORT}")
    return 0 if merged else 1
