"""The morning report, and the review fix's PR body and findings."""

import re

from .nightfiles import follow_up_line, merged_follow_ups, read_night
from .preflight import branch_line
from .report_gaps import gap_lines, gaps
from .settings import setup_text
from .text import cut, elapsed
from .tickets import BY_YOU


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
        skipped = "; the test writer was skipped" if v.get("testWriterSkipped") else ""
        notes.append(f"no automated tests: criteria are by hand{skipped}")
    if v.get("status") == "stopped":
        notes.append(f"{v['reason']}{next_step(v)}")
    if v.get("outsideChecks"):
        notes.append(f"outside checks, not gating: {', '.join(v['outsideChecks'])}")
    return notes


def render_report(state):
    """report.md for the night in `state`, as a string."""
    t = read_night(state)
    costs = {}
    for r in sorted(t.runs, key=lambda r: r.name):
        costs.setdefault(r.key, []).append((r.kind, r.cost))
    date = state.name
    lines = [f"# night-flow report {date}", ""]
    if t.night.get("nightBranch"):
        lines += [branch_line(t.night["nightBranch"]), ""]
    lines += ticket_sections(t, costs)
    lines += not_started_lines(t.night, t.snap, t.results)
    for s in t.night.get("stops", []):
        lines += [f"Night stopped: {s}", ""]
    lines += follow_up_lines(t.follow)
    lines += night_notes(t.night)
    total = sum(c for ticket in costs.values() for _, c in ticket)
    lines += [
        f"Total cost: ${total:.2f} (total_cost_usd; notional on a subscription)",
        "",
        f"Diff: git diff night-start-{date}..night/{date}",
    ]
    if t.review is not None:
        lines += ["", "## Review", "", t.review.strip()]
    if t.fix:
        lines += ["", *fix_lines(t.fix)]
    lines += ["", *gap_lines(gaps(t))]
    return "\n".join(lines)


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
    runs_text = ", ".join(f"{kind} ${c:.2f}" for kind, c in runs)
    if k in t.took:
        runs_text += f"; {elapsed(t.took[k])}"
    if v.get("tmp"):
        runs_text += f"; temp folder {v['tmp']}"
    setup = f" [{setup_text(v['setup'])}]" if "setup" in v else ""
    extra = "".join(f" — {x}" for x in ticket_notes(v))
    return f"- #{k} {v.get('title', '')} {v.get('pr', '')} ({runs_text}){setup}{extra}"


def not_started_lines(night, snap, results):
    """The report's Not started section: the queue's tickets that never started, and why."""
    rest = [n for n in snap["tickets"] if str(n) not in results]
    if not rest:
        return []
    reasons = night.get("notReady", {})
    return [
        f"## Not started ({len(rest)})",
        "- "
        + ", ".join(f"#{n}" + (f" ({reasons[str(n)]})" if str(n) in reasons else "") for n in rest),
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


def verified(findings, out, changed):
    """The findings (numbers) the fix agent said it fixed and the script sees a change for: a
    file the fix commits changed is the one the agent named for it, or is named in the finding
    itself (#136). The others are "not verified", never "fixed"."""
    left = {x["finding"] for x in out.get("left") or []}
    named = {x["finding"]: x.get("file", "") for x in out.get("fixed") or []}
    out_ = []
    for i, f in enumerate(findings, 1):
        if i in left:
            continue
        own = named.get(i, "").split(":")[0].strip()
        if (own and own in changed) or any(c in f for c in changed):
            out_.append(i)
    return out_


def fix_state(i, done, checked):
    """A finding in the PR body and the report: fixed, not verified, or left."""
    if i not in done:
        return "left"
    return "fixed" if checked is None or i in checked else "not verified"


def fix_body(base, findings, out, checked=None):
    """The review-fix PR's body, from the fix agent's answer: a summary line, a table of the
    findings, the checks it ran, what it left, the merge danger, and night-flow's note (#108)."""
    fixed = {x["finding"]: x for x in out.get("fixed") or []}
    left = {x["finding"]: x["why"] for x in out.get("left") or []}
    # as in the report: a finding the agent didn't leave is fixed, if the script sees a change
    # for it (`checked`), else not verified
    done = [i for i in range(1, len(findings) + 1) if i not in left]
    unsure = [i for i in done if fix_state(i, done, checked) == "not verified"]
    rows = []
    for i, f in enumerate(findings, 1):
        x = fixed.get(i, {}) if i in done else {}
        state = fix_state(i, done, checked)
        rows.append(
            f"| {i} | {cell(f)} | {state} | {cell(x.get('file', ''), 60)} | "
            f"{cell(x.get('test', ''), 80)} |"
        )
    checks = [f"- `{c['command']}`: {c['result']}" for c in out.get("checks") or []]
    morning = [
        f"- {i}. {cut(findings[i - 1], 80)}: {left.get(i) or 'not fixed, no reason given'}"
        for i in range(1, len(findings) + 1)
        if i not in done
    ]
    parts = [
        "## Summary",
        f"{len(done) - len(unsure)} of {len(findings)} review findings fixed, "
        + (f"{len(unsure)} not verified (no change to a file it names), " if unsure else "")
        + f"{len(findings) - len(done)} left. {out.get('message', '').strip()}".strip(),
        "## Findings",
        "| # | Finding | Fixed | File | Test that shows the fix |\n|---|---|---|---|---|\n"
        + "\n".join(rows),
        "## Evidence",
        "\n".join(checks) or "The fix agent named no checks.",
        "## Left for the morning",
        "\n".join(morning) or "Nothing: every finding is fixed.",
        "## Merge danger",
        (out.get("danger") or "").strip() or "The fix agent named none.",
        f"Opened by night-flow: fixes for the review of {base}.",
    ]
    return "\n\n".join(parts)


def findings_md(what, findings):
    """The numbered findings file a fix agent reads."""
    lines = numbered(findings, "\n")
    return f"# Review findings for {what}\n\n{lines}\n"


def numbered(findings, sep=" "):
    """Findings numbered, each on one line, joined by `sep`: a space for a stop reason (one
    report line), a newline for a findings file."""
    return sep.join(f"{i}. {' '.join(f.split())}" for i, f in enumerate(findings, 1))


def fix_lines(fix):
    """The review fix in the report: each finding fixed (its PR merged and the agent didn't leave it) or left."""
    merged = fix["status"] == "merged"
    lines = [
        "## Review findings",
        "",
        f"Fix PR {fix['pr']} merged"
        if merged
        else f"Review fix {fix['status']}: {fix.get('reason', 'it did not finish')}"
        + (f" ({fix['pr']})" if fix.get("pr") else ""),
        "",
    ]
    checked = fix.get("verified")  # none in a fix.json from before #136
    for i, f in enumerate(fix["findings"], 1):
        why = fix["left"].get(str(i))
        if merged and why is None:
            mark = "fixed" if checked is None or i in checked else "not verified"
        else:
            mark = "left" + (f" ({why})" if why else "")
        lines.append(f"{i}. {mark} — {f}")
    return lines
