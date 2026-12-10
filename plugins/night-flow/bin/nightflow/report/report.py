"""The morning report."""

import re

from ..core import night_start_tag
from ..folder.follow_ups import follow_up_line, merged_follow_ups
from ..folder.night_files import read_night
from ..folder.tickets import BY_YOU
from ..github.preflight import branch_line
from ..settings import setup_text
from ..text import cut, elapsed, step_name
from .report_gaps import gap_lines, gaps


def next_step(entry):
    """What happens to a stopped ticket, after its reason in the report."""
    if entry.get("reason") == BY_YOU:
        return "; `night-flow start --resume` runs it again"
    return "; the next night redoes it" if entry.get("cleaned") else ""


def ticket_notes(v):
    """What the report says after a ticket's line, in order: changed tests,
    by-hand criteria, its stop reason and what comes next, outside checks."""
    notes = []
    if v.get("changedTests"):
        notes.append(f"changed existing tests: {', '.join(v['changedTests'])}")
    if v.get("status") == "merged" and v.get("partial"):
        notes.append(f"issue still open: {v['partial']}")
    if v.get("noTests"):
        notes.append("no automated tests: criteria are by hand; the test writer was skipped")
    if v.get("status") == "stopped":
        notes.append(f"{v['reason']}{next_step(v)}")
    if v.get("outsideChecks"):
        notes.append(f"outside checks, not gating: {', '.join(v['outsideChecks'])}")
    return notes


def render_report(folder_path):
    """report.md for the night in `folder_path`, as a string."""
    t = read_night(folder_path)
    costs = {}
    for r in sorted(t.runs, key=lambda r: r.name):
        costs.setdefault(r.key, []).append((r.kind, r.cost))
    date = folder_path.name
    lines = [f"# night-flow report {date}", ""]
    if t.night.get("nightBranch"):
        lines += [branch_line(t.night["nightBranch"]), ""]
    if (t.night.get("nightPr") or {}).get("url"):
        pr = t.night["nightPr"]
        lines += [f"Night PR {pr['url']}: CI {ci_state(pr)}", ""]
    lines += ticket_sections(t, costs)
    lines += not_started_lines(t.night, t.snap, t.results)
    for s in t.night.get("stops", []):
        lines += [f"Night stopped: {s}", ""]
    lines += follow_up_lines(t.follow)
    lines += night_notes(t.night)
    lines += [
        f"Total cost: ${total_cost(t.runs):.2f} (total_cost_usd; notional on a subscription)",
        "",
        f"Diff: git diff {night_start_tag(date)}..night/{date}",
    ]
    if t.review is not None:
        lines += ["", "## Review", "", t.review.strip()]
    if t.fix:
        lines += ["", *fix_lines(t.fix, f"night/{date}")]
    lines += ["", *gap_lines(gaps(t))]
    return "\n".join(lines)


def ci_state(pr):
    """The night PR's CI as the night left it (#440): green, stopped and why, or not waited
    for."""
    if pr.get("green"):
        return "green"
    if pr.get("stopped"):
        return f"stopped: {pr['stopped']}"
    return "not waited for"


def ticket_sections(t, costs):
    """The report's Merged, Stopped and Running sections: one line per ticket, with its runs'
    costs (`costs`: key -> [(kind, cost)]) and its notes."""
    lines = []
    for status in ("merged", "stopped", "running"):
        rows = {k: v for k, v in t.results.items() if v.get("status") == status}
        if rows:
            lines.append(f"## {status.capitalize()} ({len(rows)})")
            for k, v in sorted(rows.items(), key=lambda kv: int(kv[0])):
                lines.append(ticket_line(t, k, v, costs.get(k, [])))
            lines.append("")
    return lines


def ticket_line(t, k, v, runs):
    """One ticket's line in the report: its title, PR, runs, time, setup and notes."""
    runs_text = ", ".join(f"{step_name(k, kind)} ${c:.2f}" for kind, c in runs)
    if k in t.took:
        runs_text += f"; {elapsed(t.took[k])}"
    if v.get("tmp"):
        runs_text += f"; temp folder {v['tmp']}"
    setup = f" [{setup_text(v['setup'])}]" if "setup" in v else ""
    extra = "".join(f" — {x}" for x in ticket_notes(v))
    return f"- #{k} {v.get('title', '')} {v.get('pr', '')} ({runs_text}){setup}{extra}"


def total_cost(runs):
    """What the night's agent `runs` cost, in dollars."""
    return sum(r.cost for r in runs)


def not_started(night, snap, results):
    """The queue's tickets that never started: (number, why, or "")."""
    reasons = night.get("notReady", {})
    queue = (snap or {}).get("tickets", [])  # none: a cleaned night's
    return [(n, reasons.get(str(n), "")) for n in queue if str(n) not in results]


def not_started_lines(night, snap, results):
    """The report's Not started section: the queue's tickets that never started, and why."""
    rest = not_started(night, snap, results)
    if not rest:
        return []
    return [
        f"## Not started ({len(rest)})",
        "- " + ", ".join(f"#{n}" + (f" ({why})" if why else "") for n, why in rest),
        "",
    ]


def follow_up_lines(follow_ups):
    """The report's Follow-ups section, from the night's follow-ups."""
    follow = merged_follow_ups(follow_ups)
    if not follow:
        return []
    return [
        f"## Follow-ups ({len(follow)})",
        "",
        *(f"- {follow_up_line(f)}" for f in follow),
        "",
        "Things agents found outside their tickets; `/night-flow:morning` offers to file each.",
        "",
    ]


def night_notes(night):
    """What the report says about the night as a whole: issues opened during it, a person's
    commits on the night branch, and the labels it removed."""
    lines = []
    opened = night.get("openedDuringNight") or {}
    if opened:
        lines += [f"## Opened during the night ({len(opened)})"]
        lines += [f"- #{k} {v}" for k, v in sorted(opened.items(), key=lambda kv: int(kv[0]))]
        lines += [""]
    if night.get("personCommits"):
        lines += [
            "The night branch got commits from a person (later tickets rebased onto them): "
            + "; ".join(night["personCommits"]),
            "",
        ]
    labels = night.get("labels") or {}
    if labels.get("tickets"):
        deleted = labels["deleted"]
        lines += [
            "Labels: the night's labels removed from "
            + ", ".join(f"#{n}" for n in labels["tickets"])
            + (f"; deleted from the repo: {', '.join(deleted)}" if deleted else ""),
            "",
        ]
    return lines


def cell(text, n=120):
    """A table cell: one line, no pipe, at most `n` characters."""
    return cut(str(text), n).replace("|", "\\|") or "-"


PROOF = re.compile(r"\S+:\d+")  # a file and line, as in `config.js:42`


def proved(out):
    """The night review's findings, plus one open finding per item it marked covered or fixed
    with no `file:line` that shows it, and the Covered section for review.md (#260)."""
    findings, lines = list(out.get("findings") or []), []
    for x in out.get("covered") or []:
        what, proof = x.get("what", ""), x.get("proof", "")
        if PROOF.search(proof):
            lines.append(f"- {what}: covered, {proof}")
        else:
            lines.append(f"- {what}: open, no file and line shows it")
            findings.append(
                f"{what}: marked covered with no file:line that shows it, so it is open (#260)"
            )
    return findings, "\n\n## Covered\n\n" + "\n".join(lines) if lines else ""


def fix_state(i, done, checked):
    """A finding in the PR body and the report: fixed, not verified, or left."""
    if i not in done:
        return "left"
    return "fixed" if checked is None or i in checked else "not verified"


def fix_head(fix, base):
    """The review fix's state in one line: its commits on the night branch `base` (#440), its
    PR merged (a night from before 0.11.7), or why it stopped."""
    if fix["status"] == "committed":
        return f"Review fixes committed to {base}"
    if fix["status"] == "merged":
        return f"Fix PR {fix['pr']} merged"
    return f"Review fix {fix['status']}: {fix.get('reason', 'it did not finish')}" + (
        f" ({fix['pr']})" if fix.get("pr") else ""
    )


def fix_done(fix):
    """Whether the review fix landed on the night branch: its findings it didn't leave count."""
    return fix["status"] in ("committed", "merged")


def fix_lines(fix, base="the night branch"):
    """The review fix in the report: each finding fixed (its commits on the night branch `base`
    and the agent didn't leave it) or left."""
    merged = fix_done(fix)
    lines = ["## Review findings", "", fix_head(fix, base), ""]
    checked = fix.get("verified")  # none in a fix.json from before #136
    for i, f in enumerate(fix["findings"], 1):
        why = fix["left"].get(str(i))
        if merged and why is None:
            mark = "fixed" if checked is None or i in checked else "not verified"
        else:
            mark = "left" + (f" ({why})" if why else "")
        lines.append(f"{i}. {mark} — {f}")
    return lines
