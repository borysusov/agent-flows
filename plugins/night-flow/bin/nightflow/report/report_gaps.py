"""The report's Gaps: what went wrong in night-flow itself, found from the night's files."""

import re

from ..agent import agent_processes
from ..core import QUEUE_LIMIT
from ..folder.night_log import is_stop, stop_line
from ..folder.tickets import TERMINAL_STOPS, night_stop_reasons
from ..kinds import GAPS, StopKind
from ..text import cut, elapsed

MAX_EVIDENCE = 10  # lines per gap; the rest are counted

# review.md of a review that didn't finish: review_stopped()'s, or a review that read only
REVIEW_NOT_DONE = re.compile(r"(The review read the code .*?\n\n)?Review \w+: ", re.S)
REVIEW_STOPPED = "review stopped: "  # night.log's line for the same stop


def far_above(values, floor):
    """Keys whose value is over twice the median and at least `floor` above it, with the
    median; at least 3 values, or none stands out."""
    if len(values) < 3:
        return [], None
    vals = sorted(values.values())
    mid = len(vals) // 2
    median = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    return [k for k, v in sorted(values.items()) if v > 2 * median and v - median >= floor], median


def gaps(t):
    """What went wrong tonight: {kind: [evidence lines]} in GAPS order, each line naming its
    ticket and where it shows (a night.log line, a run file, results.json). Empty when nothing
    went wrong."""
    found = {}
    for part in (stop_gaps, log_gaps, queue_gaps, outlier_gaps):
        for kind, line in part(t):
            found.setdefault(kind, []).append(line)
    return {k: found[k] for k in GAPS if k in found}


def where(*places):
    """Where a gap shows, as " (night.log 22:05:00; runs/…)", or ""."""
    places = [p for p in places if p]
    return f" ({'; '.join(places)})" if places else ""


def logged(line):
    """Where a night.log Line is, or None for none."""
    return f"night.log {line.time}" if line else None


def stop_gaps(t):
    """The night's stops, each ticket's stop (by you: none), a ticket a dead night left
    `running`, the review and its fix."""
    stops = night_stop_reasons(t.night)
    for reason in stops:
        at = logged(stop_line(t.log, night=reason))
        yield reason.kind, f"night: {cut(reason)}{where(at)}"
    dead = not agent_processes.alive(t.night.get("pid"))
    for k, v in sorted(t.results.items(), key=lambda kv: int(kv[0])):
        reason = v.get("reason", "")
        if v.get("status") == "stopped" and reason not in stops and reason not in TERMINAL_STOPS:
            runs = [r.name for r in t.runs if r.key == k]
            last = f"runs/{runs[-1]}" if runs else None
            at = logged(stop_line(t.log, ticket=k))
            kind = v.get("kind") or StopKind.STOP
            yield kind, f"#{k}: {cut(reason)}{where(at, last, v.get('pr'))}"
        if v.get("status") == "running" and dead:
            end = t.log and f"night.log ends at {t.log[-1].time}: {cut(t.log[-1].msg, 80)}"
            yield StopKind.UNFINISHED, f"#{k}: still `running` in results.json{where(end)}"
    review = t.review and REVIEW_NOT_DONE.match(t.review)
    # "Review blocked: …", "Review stopped: …", after the setup note if any; Ctrl+C is no gap
    if review and not t.review.endswith(TERMINAL_STOPS):
        yield (
            StopKind.REVIEW_RUN,
            f"night: {cut(t.review[len(review.group(1) or '') :])} (review.md)",
        )
    if t.fix and t.fix.get("status") == "stopped" and t.fix.get("reason") not in TERMINAL_STOPS:
        yield (
            StopKind.REVIEW_RUN,
            f"night: review fix stopped: {cut(t.fix.get('reason', ''))} (fix.json)",
        )


def log_gaps(t):
    """night.log's events by their kind tag, a PR's line under its ticket; agent runs refused
    a tool. A stop's own line is stop_gaps' to show, and so is the review's stop that
    review.md already says."""
    by_pr = {v["pr"].rsplit("/", 1)[-1]: k for k, v in t.results.items() if v.get("pr")}
    if t.fix and t.fix.get("pr"):
        by_pr[t.fix["pr"].rsplit("/", 1)[-1]] = "night"
    for line in t.log:
        kind = None if is_stop(line.msg) or in_review_md(t, line) else line.kind
        if kind:
            pr = re.search(r"pull/(\d+)|^PR (\d+) ", line.msg)
            ticket = by_pr.get(next(g for g in pr.groups() if g)) if pr else None
            mine = f"#{ticket}: " if ticket else ""
            yield kind, f"{mine}{cut(line.msg)} (night.log {line.time})"
    for r in t.runs:
        denials = r.data.get("permission_denials") or []
        tools = sorted({str(d.get("tool_name", "?")) for d in denials if isinstance(d, dict)})
        if tools:
            owner = f"#{r.key}" if r.key.isdigit() else r.key
            yield StopKind.DENIED, f"{owner}: {', '.join(tools)} (runs/{r.name})"


def in_review_md(t, line):
    """Whether night.log's `line` is the review's stop that review.md says too: stop_gaps
    shows it from there, once."""
    said = line.msg.startswith(REVIEW_STOPPED) and REVIEW_NOT_DONE.match(t.review or "")
    return bool(said) and t.review.endswith(line.msg[len(REVIEW_STOPPED) :])


def queue_gaps(t):
    """Tickets in the snapshot that never started, with why, unless that's a ticket of
    tonight's that didn't merge (its own gap says why) or the night ended early."""
    tonight = set(t.snap["tickets"])
    reasons = t.night.get("notReady", {})
    early = t.night.get("stops") or any(v.get("status") == "running" for v in t.results.values())
    for n in t.snap["tickets"]:
        why = reasons.get(str(n))
        blockers = {int(b) for b in re.findall(r"#(\d+)", why or "")}
        if str(n) in t.results or ((why or "").startswith("blocked by") and blockers <= tonight):
            continue
        if why:
            yield StopKind.NOT_STARTED, f"#{n}: {why} (results.json _night.notReady)"
        elif not early:
            yield StopKind.NOT_STARTED, f"#{n}: never read as ready, and no reason recorded"
    if len(t.snap["tickets"]) >= QUEUE_LIMIT:
        yield (
            StopKind.NOT_STARTED,
            (
                f"snapshot.json: {len(t.snap['tickets'])} tickets, the most it reads: more may "
                "carry the label"
            ),
        )


def outlier_gaps(t):
    """Tickets that cost or took far more than the night's others."""
    cost = {}
    for r in t.runs:
        if r.key.isdigit():
            cost[r.key] = cost.get(r.key, 0) + r.cost
    high, median = far_above(cost, 1.0)
    for k in high:
        yield (
            StopKind.OUTLIER,
            f"#{k}: ${cost[k]:.2f}, the night's median ${median:.2f} (runs/{k}-*.json)",
        )
    high, median = far_above(t.took, 15 * 60)
    for k in high:
        took = elapsed(t.took[k])
        yield StopKind.OUTLIER, f"#{k}: {took}, the night's median {elapsed(median)} (night.log)"


def gap_lines(found):
    """The report's Gaps section: per gap, its evidence, a check and a proposed ticket."""
    if not found:
        return ["## Gaps", "", "None: no stops, red CI, conflicts, waits or outliers tonight."]
    lines = [  # the heading stays `## Gaps`: the morning retro looks for it
        "## Gaps",
        "",
        f"{len(found)} {'gap' if len(found) == 1 else 'gaps'} in night-flow itself, found by the "
        "script in the night's files (results.json, night.log, runs/, fix.json, review.md). "
        "Nothing was filed: open the proposed tickets you want in agent-flows.",
    ]
    for i, (kind, evidence) in enumerate(found.items(), 1):
        gap = GAPS[kind]
        more = len(evidence) - MAX_EVIDENCE
        lines += ["", f"### {i}. {gap.what}", ""]
        lines += [f"- {e}" for e in evidence[:MAX_EVIDENCE]]
        if more > 0:
            lines.append(f"- and {more} more")
        lines += ["", f"Check: {gap.check}", "", f"Proposed ticket: {gap.title}"]
    return lines
