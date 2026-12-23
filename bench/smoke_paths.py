"""Which of the smoke's hard paths a repo's nights took, from the nights' events and what GitHub
shows, never from an agent's words."""

import json
import sys

import setup

NF = setup.BENCH.parent / "plugins" / "night-flow" / "bin"
sys.path.insert(0, str(NF))  # bin/night-flow runs the nf package
from nf import events as nf_events  # noqa: E402
from nf import report as nf_report  # noqa: E402


class NotRun(Exception):
    """A path the nights didn't take; its text says what is missing."""


def nights(repo):
    """The folders of the nights that ran on `repo`, oldest first."""
    found = (setup.STATE / repo.replace("/", "-")).glob("v2-*")
    return sorted(found, key=lambda f: (f.name[3:13], int(f.name[14:] or 1)))


def of(events, ticket):
    return [e for e in events if e["ticket"] == ticket]


def in_order(events, *names):
    """The first event of each of `names`, each after the one before it; NotRun when one is
    missing."""
    found, rest = [], iter(events)
    for name in names:
        event = next((e for e in rest if e["event"] == name), None)
        if not event:
            after = f" after `{names[len(found) - 1]}`" if found else ""
            raise NotRun(f"no `{name}` event{after}")
        found.append(event)
    return found


def pr_of(events, n):
    """Ticket `n`'s last PR: a resume starts a ticket again, with a new one."""
    in_order(of(events, n), "PR opened")
    return [e["pr"] for e in of(events, n) if e["event"] == "PR opened"][-1]


def pr_view(pr, *fields):
    return json.loads(setup.run("gh", "pr", "view", pr, "--json", ",".join(fields)))


def red_ci(repo, tickets, first, second):
    """Red CI on a ticket PR: one re-run, then a CI fix agent whose commits were pushed."""
    n = tickets["red"]
    mine = of(first, n)
    _, red, *_ = in_order(mine, "CI re-run", "CI red", "CI fix agent done", "pushed")
    again = sum(e["event"] == "CI re-run" for e in mine[: mine.index(red)])
    if again != 1:
        raise NotRun(f"#{n} had {again} re-runs before its CI fix, not one")
    runs = setup.api(f"repos/{repo}/actions/runs?branch=ticket/{n}&per_page=100")["workflow_runs"]
    if not any(r["run_attempt"] == 2 and r["conclusion"] == "failure" for r in runs):
        raise NotRun(f"GitHub shows no run on ticket/{n} that failed at its second attempt")
    return f"#{n}: {red['checks']} failed twice on {red['head']}, then a CI fix was pushed"


def moved_branch(repo, tickets, first, second):
    """The night branch moved while a ticket was in CI, by the commit its own workflow pushed
    there, and the ticket was rebased onto that commit."""
    n = tickets["red"]
    mine = of(first, n)
    rebased, _ = in_order(mine, "rebased", "pushed")
    branch, onto = in_order(of(first, "night"), "opened")[0]["branch"], rebased["onto"]
    commits = setup.api(f"repos/{repo}/commits?sha={branch}&per_page=100")
    moved = [c["sha"] for c in commits if c["commit"]["message"].startswith(tickets["moved"])]
    if not any(sha.startswith(onto) for sha in moved):
        raise NotRun(f"#{n} was rebased onto {onto}, which isn't the commit its CI pushed")
    times = sum(e["event"] == "rebased" for e in mine)
    again = f" (rebased {times} times)" if times > 1 else ""
    conflicts = ", ".join(rebased["conflicts"]) or "none"
    return f"#{n}: rebased onto {onto} on {branch}; conflicts: {conflicts}{again}"


def refused_merge(repo, tickets, first, second):
    """GitHub refused the merge of a ticket whose CI was green: the ticket stopped with the
    refusal, on its PR too, and another ticket started after it."""
    n = tickets["refused"]
    mine = of(first, n)
    stopped = in_order(mine, "stopped")[0]
    before = mine[mine.index(stopped) - 1]["event"]
    if before != "CI green":
        raise NotRun(f"#{n} stopped after `{before}`, not right after `CI green`")
    later = first[first.index(stopped) :]
    if not any(e["event"] == "started" and e["ticket"] != n for e in later):
        raise NotRun(f"no ticket started after #{n} stopped")
    pr, words = pr_of(first, n), stopped["words"]
    view = pr_view(pr, "state", "comments")
    if view["state"] != "OPEN":
        raise NotRun(f"GitHub shows {pr} {view['state']}, not open")
    if not any(words in c["body"] for c in view["comments"]):
        raise NotRun(f"{pr} has no comment with the stop's words")
    return f"#{n}: {pr} stopped with: {' '.join(words.split())}"


def waited(repo, tickets, first, second):
    """A ticket blocked by one that merged tonight started after that merge, from a night branch
    with its work, and merged too."""
    n, on = tickets["waiting"], tickets["red"]
    merged, mine = in_order(of(first, on), "merged")[0], of(first, n)
    started = in_order(mine, "started", "merged")[0]
    if first.index(started) < first.index(merged):
        raise NotRun(f"#{n} started before #{on} merged")
    landed = pr_view(merged["pr"], "mergeCommit")["mergeCommit"]["oid"]
    head = pr_view(pr_of(first, n), "headRefOid")["headRefOid"]
    commits = setup.api(f"repos/{repo}/commits?sha={head}&per_page=100")
    if landed not in [c["sha"] for c in commits]:
        raise NotRun(f"#{n} was built without #{on}'s work, {landed[:7]}")
    return f"#{n}: started once #{on} merged, on top of its {landed[:7]}, and merged"


def cut_off(repo, tickets, first, second):
    """The night was cut off while a ticket was going, then resumed to its end; the ticket
    started again, with one PR in place of the one it had."""
    n = tickets["refused"]
    resumed, _ = in_order(of(first, "night"), "resumed", "ended")
    at = first.index(resumed)
    before = [e["event"] for e in of(first[:at], n)]
    if "started" not in before or any(e in nf_report.ENDS for e in before):
        raise NotRun(f"#{n} wasn't going when the night was cut off")
    if not any(e["event"] in nf_report.ENDS for e in of(first[at:], n)):
        raise NotRun(f"#{n} never ended after the resume")
    listed = setup.run(
        "gh", "pr", "list", "-R", repo, "--head", f"ticket/{n}", "--state", "all",
        "--json", "url,state", "--limit", "20",
    )  # fmt: skip
    prs = [p for p in json.loads(listed) if p["state"] != "CLOSED"]
    if len(prs) != 1:
        raise NotRun(f"GitHub shows {len(prs)} PRs from ticket/{n} not closed, not one")
    return f"#{n}: cut off after `{before[-1]}`, resumed at {resumed['at']} in {prs[0]['url']}"


def second_night(repo, tickets, first, second):
    """A second night while the first one's night PR was open: it started none of the first
    one's tickets."""
    if not second:
        raise NotRun("no second night ran")
    opened, _ = in_order(of(second, "night"), "opened", "ended")
    pr = in_order(of(first, "night"), "night PR opened")[0]["pr"]
    view = pr_view(pr, "createdAt", "closedAt")
    if view["createdAt"] > opened["at"] or (view["closedAt"] or "9") < opened["at"]:
        raise NotRun(f"{pr} wasn't open when the second night opened, at {opened['at']}")
    queued = {e["ticket"] for e in first if e["event"] == "queued"}
    again = {e["ticket"] for e in second if e["event"] == "started"} & queued
    if again:
        raise NotRun(f"it started {', '.join(f'#{n}' for n in sorted(again))} again")
    looked = ", ".join(f"#{e['ticket']}" for e in second if e["event"] == "queued") or "nothing"
    return f"{opened['branch']}: queued {looked}, started none, with {pr} open"


PATHS = (
    ("red CI: one re-run, then a CI fix", red_ci),
    ("the night branch moved while a ticket was in CI: a rebase", moved_branch),
    ("GitHub refused a merge: the ticket stopped, the night went on", refused_merge),
    ("a ticket waited for another, then was built on its work", waited),
    ("a night cut off mid-ticket, then --resume", cut_off),
    ("a second night while the first night PR is open", second_night),
)


def verdicts(repo, tickets, folders):
    """A line for each path, saying the nights in `folders` took it and what shows it, or why
    not; and whether every path ran. `tickets`: the numbers of the `red`, the `refused`
    and the `waiting` ticket, and the message of the commit that `moved` the night branch."""
    logs = [nf_events.read(f) for f in folders]
    first, second = logs[0], logs[1] if len(logs) > 1 else []
    lines = []
    for path, shown in PATHS:
        try:
            lines.append(f"ran      {path}\n         {shown(repo, tickets, first, second)}")
        except NotRun as e:
            lines.append(f"NOT RUN  {path}: {e}")
    return lines, not any(line.startswith("NOT RUN") for line in lines)
