"""Which tickets start now: lanes, the solo rule, the cap, and why the others wait."""

from .core import SOLO


def lane(issue):
    """Its lane:* label; a ticket with none is in a lane of its own."""
    return next((x for x in issue["labels"] if x.startswith("lane:")), f"#{issue['number']}")


def is_spec(issue):
    """A spec is the parent of tickets, never a ticket itself."""
    return "spec" in issue["labels"] or (issue.get("subIssuesSummary") or {}).get("total", 0) > 0


def slot(issue):
    """What a running ticket holds: SOLO (the whole machine) or its lane."""
    return SOLO if SOLO in issue["labels"] else lane(issue)


def not_ready(c, running, label):
    """Why a candidate can't start even with its lane and a slot free, or None."""
    blockers = [f"#{b['number']}" for b in c["blockedBy"] if b["state"] != "CLOSED"]
    if c["number"] in running:
        return "running"
    if c["state"] != "OPEN":
        return "closed"
    if label not in c["labels"]:
        return f"no longer labelled {label}"
    if is_spec(c):
        return "a spec (the spec label or sub-issues), not a ticket"
    if c["assignees"]:  # someone else's: candidates() drops the signed-in user (#182)
        return f"assigned to {', '.join(a['login'] for a in c['assignees'])}"
    if c["has_branch"]:
        return f"a ticket/{c['number']}-* branch exists from an earlier run"
    if blockers:
        return f"blocked by {', '.join(blockers)}"
    return None


def ready(c, running, label):
    """A candidate that starts as soon as its lane and a slot are free."""
    return not_ready(c, running, label) is None


def fits(n, running, parked, cap):
    """Ticket `n`, back from waiting on CI, may run agents again: as pick() would start it now.
    `running`: {number: slot} of every ticket; `parked`: those whose PR waits on CI."""
    active = {k: v for k, v in running.items() if k not in parked and k != n}
    if len(active) >= cap:
        return False
    if running.get(n) == SOLO:
        return not active
    return SOLO not in active.values()


def pick(candidates, running, cap, label, held=()):
    """Tickets to start now. candidates: issue dicts in queue order; running: {number: slot} of
    the tickets on the machine; held: the lanes of tickets whose PR waits on CI (their slot is
    free, their lane isn't). A solo ticket starts only when nothing runs, and nothing starts
    beside it; the others go ahead of it meanwhile."""
    busy, picks = set(running.values()), []
    if SOLO in busy:
        return []
    busy |= set(held)
    for c in candidates:
        if len(running) + len(picks) >= cap:
            break
        if not ready(c, running, label):
            continue
        if lane(c) in held:
            continue
        if slot(c) == SOLO:
            if running or picks:
                continue
            return [c["number"]]
        if lane(c) in busy:
            continue
        busy.add(lane(c))
        picks.append(c["number"])
    return picks


def queue_waits(candidates, running, picks, label, held=()):
    """What each ready ticket that pick() left out waits for: {number: text}. `running` and
    `held` are as pick() got them, before `picks` started."""
    busy = set(running.values()) | set(held) | {slot(c) for c in candidates if c["number"] in picks}
    out = {}
    for c in candidates:
        if c["number"] in picks or not ready(c, running, label):
            continue
        if SOLO in busy:
            out[c["number"]] = "waiting for the solo ticket to end"
        elif slot(c) == SOLO:
            out[c["number"]] = "waiting to run alone"
        elif lane(c) in busy:
            out[c["number"]] = f"waiting for a lane ({lane(c)})"
        else:
            out[c["number"]] = "waiting for a free slot"
    return out
