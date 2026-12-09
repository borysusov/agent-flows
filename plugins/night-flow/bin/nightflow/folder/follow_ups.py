"""Follow-ups: what agents noticed outside their ticket, from each answer to the report (#118)."""

import re

from ..core import handoff


def follow_ups(answer):
    """The well-formed follow-ups in an agent's answer: [{title, why}], each cut short. A
    missing or malformed list gives none; it never stops a ticket (#118)."""
    items = (answer or {}).get("followUps") if isinstance(answer, dict) else None
    out = []
    for x in items if isinstance(items, list) else []:
        title = x.get("title") if isinstance(x, dict) else None
        if isinstance(title, str) and title.strip():
            why = x.get("why") if isinstance(x.get("why"), str) else ""
            out.append({"title": " ".join(title.split())[:120], "why": " ".join(why.split())[:300]})
    return out


def follow_up_key(title):
    """A follow-up's title with case, spaces and end punctuation aside."""
    return re.sub(r"[\s.:;!]+$", "", " ".join(title.lower().split()))


def merged_follow_ups(found):
    """The open follow-ups from every agent, the same title once: [{title, why, tickets}], in
    the order first found. One a later run named in `resolved` is left out (#249), once that
    run's PR merged (#320)."""
    merged = {}
    for f in found:
        if "pending" in f:  # its PR hasn't merged (#320)
            continue
        if "resolved" in f:
            merged.pop(follow_up_key(f["resolved"]), None)
            continue
        key = follow_up_key(f["title"])
        m = merged.setdefault(key, {"title": f["title"], "why": f["why"], "tickets": []})
        if f["ticket"] not in m["tickets"]:
            m["tickets"].append(f["ticket"])
        m["why"] = m["why"] or f["why"]
    return list(merged.values())


def resolved(answer):
    """The follow-up titles an agent's answer says its change addressed (#249)."""
    items = (answer or {}).get("resolved") if isinstance(answer, dict) else None
    return [x for x in items if isinstance(x, str) and x.strip()] if isinstance(items, list) else []


def follow_up_line(f):
    """One follow-up as the report and the end box show it."""
    where = ", ".join(f"#{t}" if str(t).isdigit() else f"the {t} review" for t in f["tickets"])
    return f"{f['title']} ({where})" + (f": {f['why']}" if f["why"] else "")


def give_follow_ups(folder, lock, wt):
    """Before an agent run: the night's open follow-ups (in its NightFolder) into the
    worktree `wt`, for the agent to name those its change addressed (#249)."""
    md = wt / handoff("follow-ups")
    with lock:
        open_ = merged_follow_ups(folder.read_follow_ups())
    if open_:
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("".join(f"- {follow_up_line(f)}\n" for f in open_))
    elif md.exists():
        md.unlink()


def keep_follow_ups(folder, lock, n, step, answer):
    """The follow-ups an agent run for `step` (its run name) on ticket `n` noted, and those it
    resolved, kept in the night's folder for the report (#118). A resolved one is "pending"
    until the ticket's PR merges (#320). The field stays "role", as older nights'
    follow-ups.json have it."""
    found = [{"ticket": n, "role": step, "pending": t} for t in resolved(answer)]
    found += [{"ticket": n, "role": step, **f} for f in follow_ups(answer)]
    with lock:
        folder.add_follow_ups(found)
