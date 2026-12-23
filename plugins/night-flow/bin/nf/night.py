"""The night: its five start checks, its open (night branch and start tag) or the resume of a
cut-off one, tonight's queue one ticket at a time, its end, and its report."""

import collections
import traceback

from . import config, end, lock, report, ticket
from .events import Events, read
from .github import LABELS, SPEC, TONIGHT, GitHub, open_blockers
from .outside import Stop
from .quiet import quiet
from .repo import Repo

# what every step of the night works through: the gateway, GitHub, the repo, the events, the
# night folder, the night branch, the merge method, the default branch and the settings
Night = collections.namedtuple(
    "Night", "outside github repo events folder branch method default config"
)

START_TAG = "night-start-"  # the tag at the commit the night started from
TRACEBACK = "traceback.txt"  # in the night folder: every unplanned error's, the latest last
MARKED = "marked"  # the event of a stopped ticket whose words and label are on GitHub
INTERRUPTED = 130  # the exit code of a night stopped by Ctrl+C, as a shell gives one


def claude_signed_in(outside):
    if outside.signed_out():
        raise Stop("claude isn't signed in (`claude auth status`): run `claude auth login`")
    outside.call("claude", ["auth", "status"], check=True)  # another failure, such as no claude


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
    names = github.label_names()
    missing = [x for x in LABELS if x not in names]
    if missing:
        missing = ", ".join(missing)
        raise Stop(f"the night's labels are missing: {missing}; /night-flow:prep adds them")
    return info


def nights(github, home):
    """The folder that holds the repo's nights under `home`."""
    return home / ".night-flow" / github.repo.replace("/", "-")


def open_night(github, repo, info, where):
    """Pick the night's id and make its folder: the first id from the date `where` gives
    (date, home) that origin has no night branch for. Return the folder, the id and the
    default branch's head, which the night starts from."""
    date, home = where
    sha = repo.fetch(info["defaultBranchRef"]["name"])
    night_id, k = date, 1
    while repo.on_origin(f"night/{night_id}"):
        k += 1
        night_id = f"{date}-{k}"
    folder = nights(github, home) / f"v2-{night_id}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder, night_id, sha


def night_folder(github, home, night_id=None):
    """The folder of the repo's night `night_id`, or of its latest; Stop when there is none. A
    night from before 0.13.0, whose folder's name has no v2-, can't be read any more."""
    mine = nights(github, home)
    if night_id and (mine / f"v2-{night_id}").is_dir():
        return mine / f"v2-{night_id}"
    found = [] if night_id else list(mine.glob("v2-*"))
    if found:
        return max(found, key=lambda f: (f.name[3:13], int(f.name[14:] or 1)))
    if any(f.is_dir() for f in ([mine / night_id] if night_id else mine.glob("20*"))):
        which = f"{night_id} is a night" if night_id else f"{github.repo} has only nights"
        gone = "from before 0.13.0, which night-flow can't show or resume any more"
        raise Stop(f"{which} {gone}: the files stay in {mine}")
    if night_id:
        raise Stop(f"{github.repo} has no night {night_id}")
    raise Stop(f"{github.repo} has no night yet: `night-flow start` runs one")


def said(folder):
    """The night's own events in `folder`, by name."""
    return [e["event"] for e in read(folder) if e["ticket"] == "night"]


def cut_off(github, home):
    """The folder and id of the repo's latest night, to resume: it must have opened and not
    ended (a night cut off by Ctrl+C, a closed lid or an error nobody planned for has no
    `ended` event)."""
    folder = night_folder(github, home)
    night_id, said_so = folder.name[3:], said(folder)
    if "ended" in said_so:
        raise Stop(f"the latest night, {night_id}, ended: run `night-flow start`")
    if "opened" not in said_so:
        raise Stop(f"the night {night_id} was cut off before it opened: start a new one")
    return folder, night_id, None


def not_ready(night, n):
    """Why ticket `n` can't start, from plain GitHub facts, or "" when it can. A blocker is
    done once its issue is closed or its ticket merged into tonight's branch: the issue itself
    closes only when the owner merges the night PR."""
    i = night.github.ticket_facts(n)
    labels = [x["name"] for x in i["labels"]]
    others = [a["login"] for a in i["assignees"] if a["login"] != night.github.login()]
    merged = [f"#{m}" for m in report.merged_tickets(read(night.folder))]
    blockers = [b for b in open_blockers(i, night.github.repo) if b not in merged]
    if i["state"] != "OPEN":
        return "closed"
    if TONIGHT not in labels:
        return f"no longer labelled {TONIGHT}"
    if SPEC in labels or (i["subIssuesSummary"] or {}).get("total"):
        return "a spec (the spec label or sub-issues), not a ticket"
    if blockers:
        return "blocked by " + ", ".join(blockers)
    if others:
        return "assigned to " + ", ".join(others)
    return ticket.held(night, n)


def ended(event):
    """How a ticket ended, from its end `event`, as run_ticket says it."""
    if event["event"] == "stopped":
        return Stop(event["words"])
    return {"merged": "", "not started": None}[event["event"]]


def run_ticket(night, issue, before=()):
    """Start ticket `issue` if GitHub's facts let it, or pick it up from GitHub when the
    night's events `before` a resume show it started; return None when it didn't start, ""
    when it merged, else its Stop. A ticket they show ended keeps its end. A stop marks
    its PR, or its issue, stopped, also one they show stopped but not marked yet."""
    n = issue["number"]
    mine = [e for e in before if e["ticket"] == n]
    ends = [e for e in mine if e["event"] in report.ENDS]
    if ends:
        end = ends[-1]
        since = [e["event"] for e in mine[mine.index(end) :]]
        if end["event"] == "stopped" and MARKED not in since:
            mark_stopped(night, n, end["words"])
        return ended(end)
    try:
        if "started" in [e["event"] for e in mine]:
            return ticket.pick_up(night, issue, mine)
        why = not_ready(night, n)
        if why:
            night.events.log(n, "not started", why=why)
            return None
        night.events.log(n, "started")
        ticket.build(night, issue)
    except Stop as e:
        night.events.log(n, "stopped", words=e.words)
        mark_stopped(night, n, e.words)
        return e
    return ""


def mark_stopped(night, n, words):
    """Mark ticket `n` stopped with `words` on GitHub: its open PR, or its issue, with the
    follow-ups its agents gave, which stay on the ticket. When GitHub won't take that either,
    the event says so and the night goes on: the stop words, not the marking's, are what the
    same-words rule compares."""
    follow = report.follow_up_lines([e for e in read(night.folder) if e["ticket"] == n])
    if follow:
        words += "\n\nFollow-ups:\n" + quiet("\n".join(follow))
    try:
        pr = night.github.open_pr(ticket.branch(n), night.branch)
        night.github.mark_stopped(n, pr, words, night.branch)
    except Stop as e:
        night.events.log(n, "not marked", words=e.words)
    else:
        night.events.log(n, MARKED)


def label_off(night, n, before=()):
    """Take the night's label off ticket `n`, which ended: running it again is the owner's
    decision. When GitHub won't, the event says so, for the report, and the night goes on. A
    resumed night leaves a label its events `before` show taken off: someone put it back."""
    if any(e["ticket"] == n and e["event"] == report.LABEL_OFF for e in before):
        return
    try:
        night.github.not_tonight(n)
    except Stop as e:
        night.events.log(n, report.LABEL_KEPT, words=e.words)
    else:
        night.events.log(n, report.LABEL_OFF)


def run_queue(night, queue, before=()):
    """Tonight's tickets `queue` (fixed when the night started), one at a time in queue order;
    `before`: the night's events before a resume. Return whether every ticket that started
    merged; a merged one leaves nothing behind. The same stop (Stop.same) on two tickets in a
    row raises Stop: the night stops."""
    last, good = "", True  # the last started ticket's Stop, "" when it merged
    for issue in queue:
        stop = run_ticket(night, issue, before)
        if stop is None:
            continue
        label_off(night, issue["number"], before)
        if not stop:
            ticket.tidy(night, issue["number"])
        if stop and last and last.same == stop.same:
            raise Stop(f"two tickets in a row stopped with: {stop.words}")
        last, good = stop, good and not stop
    return good


def opened(night, night_id, sha):
    """Open the night on origin from `sha` and read tonight's queue; return it. A repo
    .night-flow.json with settings to move is one event, saying how (#444)."""
    night.repo.open_night(night.branch, f"{START_TAG}{night_id}", sha)
    night.events.log("night", "opened", branch=night.branch, repo=night.github.repo, start=sha[:7])
    move = config.to_move(night.repo.top, night.folder.parent)
    if move:
        night.events.log("night", "repo settings ignored", how="\n".join(move))
    queue = night.github.queue()
    for issue in queue:
        night.events.log(issue["number"], "queued", title=issue["title"])
    return queue


def resumed(night):
    """Tonight's queue as the night's events list it, and those events, for a resume."""
    before = read(night.folder)
    queue = [{"number": e["ticket"], "title": e["title"]} for e in before if e["event"] == "queued"]
    night.events.log("night", "resumed")
    return queue, before


def made(night, info, say, see=None):
    """`night` with its events (said on `say`, or seen by `see`: Events), its branch, merge
    method and default branch from gh's view of the repo `info`; each wait of the one failure
    rule is an event. The repo's lock says it is this night that runs."""
    lock.name(night.folder.parent, night.folder.name[3:])
    events = Events(night.folder, say, see)
    night.outside.waiting = lambda words, seconds: events.log(
        "night", "waiting", seconds=seconds, words=words
    )
    return night._replace(
        events=events,
        branch=f"night/{night.folder.name[3:]}",
        method=night.github.merge_method(info),
        default=info["defaultBranchRef"]["name"],
    )


def close(night, say, code):
    """Write the night's report, say where it is, and return the exit `code`."""
    report.write(night.folder)
    say(f"report: {night.folder / report.REPORT}")
    return code


def crashed(night, say, event, error):
    """End the night on `error`, which nobody planned for: its traceback goes in the night's
    folder, its kind in `event`, then the report. Its message, which may name a path or more of
    this machine, stays here, in the traceback and on the terminal: a report may go on GitHub.
    Return exit code 1."""
    path = night.folder / TRACEBACK
    with open(path, "a", encoding="utf-8", errors="replace") as f:
        f.write("".join(traceback.format_exception(type(error), error, error.__traceback__)) + "\n")
    what = type(error).__name__
    words = f"an error night-flow didn't plan for: {what} ({TRACEBACK} in the night's folder)"
    try:  # the report is written even when the live screen's drawing is what fails
        night.events.log("night", event, words=words)
    finally:
        say(f"{what}: {' '.join(str(error).split())[:300]}")
        say(f"traceback: {path}")
        code = close(night, say, 1)
    return code


def start(outside, top, where, say=print, resume=False, see=None):
    """Run a night of the repo checked out at `top`, named from the date `where` gives (date,
    home), its folder under home: the start checks, the open, tonight's queue, the report;
    with `resume`, continue the latest night cut off instead, from GitHub and its events. An
    error nobody planned for, like Ctrl+C, leaves the night cut off, for `resume` to go on from.
    Return the exit code: 0 when every ticket that started merged and the night didn't stop.
    Each wait of the one failure rule is an event; with `see`, a live screen's, each event
    goes to it instead of its line to `say`."""
    github, repo = GitHub(outside), Repo(outside, top)
    _, home = where
    try:
        info = start_checks(outside, github, repo)
        cfg = config.load(nights(github, home))
        found = cut_off(github, home) if resume else open_night(github, repo, info, where)
    except Stop as e:
        say(f"night-flow can't {'resume' if resume else 'start'} the night: {e.words}")
        return 1
    folder, night_id, sha = found
    night = made(Night(outside, github, repo, None, folder, None, None, None, cfg), info, say, see)
    events = night.events
    try:
        queue, before = resumed(night) if resume else (opened(night, night_id, sha), ())
        merged = run_queue(night, queue, before)
        merged = end.finish(night, night_id, before) and merged
    except Stop as e:
        events.log("night", "stopped", words=e.words)
        merged = False
    except KeyboardInterrupt:  # GitHub keeps what landed; nothing more is sent
        events.log("night", "stopped", words="Ctrl+C")
        return close(night, say, INTERRUPTED)
    except Exception as e:
        return crashed(night, say, "stopped", e)
    events.log("night", "ended")
    return close(night, say, 0 if merged else 1)


def ended_night(outside, top, home, night_id, say):
    """The Night of the repo's night `night_id` (else its latest) after the start checks, which
    must have ended; Stop otherwise."""
    github, repo = GitHub(outside), Repo(outside, top)
    info = start_checks(outside, github, repo)
    cfg = config.load(nights(github, home))
    folder = night_folder(github, home, night_id)
    if "ended" not in said(folder):
        raise Stop(f"{folder.name[3:]} hasn't ended: `night-flow start --resume` it first")
    return made(Night(outside, github, repo, None, folder, None, None, None, cfg), info, say)


def again(night):
    """The branch of a night review run again: one origin has never had."""
    k = 1
    while night.repo.on_origin(f"review-fix/{night.folder.name[3:]}-again-{k}"):
        k += 1
    return f"review-fix/{night.folder.name[3:]}-again-{k}"


def review(outside, top, home, night_id=None, say=print):
    """`night-flow review`: run an ended night's end again, from its night review on, on a
    branch of its own; a night that merged no ticket runs no agent. Return the exit code."""
    night = ended_night(outside, top, home, night_id, say)
    if not report.merged_tickets(read(night.folder)):
        say("nothing merged that night, nothing to review")
        return 0
    branch = again(night)  # first: when origin can't be asked, the night's report stays as it is
    night.events.log("night", "review again")
    try:
        good = end.finish(night, night.folder.name[3:], branch=branch)
    except KeyboardInterrupt:
        good = None
    except Exception as e:
        return crashed(night, say, "night review stopped", e)
    night.events.log("night", "ended")
    return close(night, say, INTERRUPTED if good is None else 0 if good else 1)
