"""The night PR's description: what the owner reads in the morning, built by the script from
the night's files (#440)."""

from ..folder.follow_ups import follow_up_line, merged_follow_ups
from ..folder.night_files import read_night
from ..folder.tickets import night_stop_reasons
from ..github.issues import quiet
from ..text import elapsed
from .report import (
    ci_state,
    decisions_left,
    fix_done,
    fix_state,
    next_step,
    not_started,
    total_cost,
)

__all__ = ["night_pr_body"]

# the body's characters at most: GitHub refuses a PR body over 65536, and `signed` adds a line
LIMIT = 60000
CUT = "\n\n… cut here to fit a PR body: the whole night is in report.md, in the night's folder."


def night_pr_body(folder_path):
    """The night PR's body for the night in `folder_path`: Summary, Before → after, the
    decisions made without the owner, Risks, the owner's checklist and Follow-ups. Agents
    wrote much of it, so it is quiet(): it notifies no one and closes no issue."""
    t = read_night(folder_path)
    tickets = sorted(t.results.items(), key=lambda kv: int(kv[0]))
    merged = [(k, v) for k, v in tickets if v.get("status") == "merged"]
    sections = [
        ("Summary", summary(t, tickets)),
        ("Before → after", [before_after(k, v) for k, v in merged]),
        ("Decisions made without you", decisions(merged)),
        ("Risks", risks(t, merged)),
        ("Your checklist", checklist(merged) or ["Nothing to check by hand."]),
        ("Follow-ups", [f"- {follow_up_line(f)}" for f in merged_follow_ups(t.follow)]),
    ]
    text = "\n\n".join(f"## {head}\n\n" + ("\n".join(lines) or "None.") for head, lines in sections)
    return capped(quiet(text))  # agents' text mentions no one and closes nothing (#484 L7)


def capped(text):
    """`text`, or its first whole lines that fit LIMIT with a pointer to report.md."""
    if len(text) <= LIMIT:
        return text
    return text[: LIMIT - len(CUT)].rsplit("\n", 1)[0] + CUT


def summary(t, tickets):
    """The night in a few lines: not to merge yet, when the review left the owner a decision,
    its counts, cost and time, the PR's CI, and why each ticket stopped or never started."""
    count = {s: sum(v.get("status") == s for _, v in tickets) for s in ("merged", "stopped")}
    rest = not_started(t.night, t.snap, t.results)
    took = elapsed(t.log[-1].at - t.log[0].at) if t.log else "no log"
    left = decisions_left(t.fix)
    lines = [f"- Don't merge yet: {left}"] if left else []  # first, before the counts (#512)
    lines += [
        f"- {count['merged']} merged, {count['stopped']} stopped, {len(rest)} not started · "
        f"${total_cost(t.runs):.2f} · {took}",
        f"- CI on this PR: {ci_state(t.night.get('nightPr') or {})}",
    ]
    lines += [
        f"- Stopped: #{k} {v.get('title', '')}: {v.get('reason', '')}{next_step(v)}"
        for k, v in tickets
        if v.get("status") == "stopped"
    ]
    lines += [f"- Not started: #{n}" + (f" ({why})" if why else "") for n, why in rest]
    lines += [f"- Night stopped: {s}" for s in night_stop_reasons(t.night)]
    return lines


def before_after(k, v):
    """A merged ticket: what it asked for, what its code agent says it built, its PR."""
    after = (v.get("summary") or "merged").strip().splitlines()[0]  # its first line only
    return f"- **#{k} {v.get('title', '')}** → {after}" + (f" ({v['pr']})" if v.get("pr") else "")


def decisions(merged):
    """Each choice a merged ticket's code agent made that its ticket didn't settle."""
    return [f"- #{k}: {d}" for k, v in merged for d in v.get("decisions") or []]


def risks(t, merged):
    """The red flags the ticket reviews accepted, the night review's findings and what became
    of each, and how much only the owner can check."""
    lines = [
        f"- #{k} red flag accepted: {f['flag']}. Why: {f['why']}"
        for k, v in merged
        for f in v.get("redFlags") or []
    ]
    lines += review_lines(t)
    by_hand = sum(len(v.get("byHand") or []) for _, v in merged)
    if by_hand:
        what = "criterion" if by_hand == 1 else "criteria"
        lines.append(f"- Only you can check: {by_hand} by-hand {what} (your checklist)")
    return lines


def review_lines(t):
    """The night review in the risks: each finding fixed, not verified or left, or that it
    found none or didn't run."""
    if t.review is None:
        return ["- Night review: didn't run"]
    if not t.fix:
        return ["- Night review: no findings"]
    fix, lines = t.fix, []
    if fix["status"] == "left":  # no commit, so no PR (#512)
        lines.append(f"- Night review fix left every finding to you: {fix.get('reason', '')}")
    elif not fix_done(fix):
        lines.append(
            f"- Night review fix {fix['status']}: {fix.get('reason', 'it did not finish')}"
        )
    left = fix.get("left") or {}
    done = [i for i in range(1, len(fix["findings"]) + 1) if str(i) not in left]
    for i, f in enumerate(fix["findings"], 1):
        state = fix_state(i, done if fix_done(fix) else [], fix.get("verified"))
        why = left.get(str(i))
        lines.append(
            f"- Night review finding {i}, {state}" + (f" ({why})" if why else "") + f": {f}"
        )
    if fix_done(fix) and fix.get("danger"):
        lines.append(f"- The night fix's merge danger: {fix['danger']}")
    return lines


def checklist(merged):
    """Each by-hand criterion of a merged ticket, with the command that checks it."""
    lines = []
    for k, v in merged:
        for c in v.get("byHand") or []:
            cmd = c.get("command") or ""
            named = cmd and f"`{cmd}`" not in c["criterion"]
            lines.append(f"- [ ] #{k} {c['criterion']}" + (f": `{cmd}`" if named else ""))
    return lines
