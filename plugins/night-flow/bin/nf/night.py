"""The night: its five start checks, its open (night branch and start tag), its ticket, and
its report."""

import collections
import json

from . import report, ticket
from .events import Events
from .github import LABELS, GitHub
from .outside import Stop
from .repo import Repo

# what every step of the night works through: the gateway, GitHub, the repo, the events, the
# night folder, the night branch and the merge method
Night = collections.namedtuple("Night", "outside github repo events folder branch method")

START_TAG = "night-start-"  # the tag at the commit the night started from


def claude_signed_in(outside):
    status = json.loads(outside.call("claude", ["auth", "status"]) or "{}")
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


def run_ticket(night, issue):
    n = issue["number"]
    night.events.log(n, "started", title=issue["title"])
    try:
        ticket.build(night, issue)
    except Stop as e:
        night.events.log(n, "stopped", words=e.words)
        return False
    return True


def start(outside, top, home, date, say=print):
    """Run a night of the repo checked out at `top`, its folder under `home`, named from
    `date`: the start checks, the open, the first ticket in the queue, the report. Return the
    exit code: 0 when every ticket merged."""
    github, repo = GitHub(outside), Repo(outside, top)
    try:
        info = start_checks(outside, github, repo)
        folder, night_id, sha = open_night(github, repo, info, (date, home))
    except Stop as e:
        say(f"night-flow can't start the night: {e.words}")
        return 1
    events = Events(folder, say)
    branch = f"night/{night_id}"
    night = Night(outside, github, repo, events, folder, branch, github.merge_method(info))
    merged = True
    try:
        repo.open_night(branch, f"{START_TAG}{night_id}", sha)
        events.log("night", "opened", branch=branch, repo=github.repo, start=sha[:7])
        queue = github.queue()
        merged = run_ticket(night, queue[0]) if queue else True
    except Stop as e:
        events.log("night", "stopped", words=e.words)
        merged = False
    report.write(folder)
    say(f"report: {folder / report.REPORT}")
    return 0 if merged else 1
