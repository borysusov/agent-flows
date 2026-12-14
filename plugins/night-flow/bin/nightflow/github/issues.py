"""A ticket's text as the agents read it, its acceptance criteria, and a PR's body."""

import hashlib
import re

from ..core import ATTRIBUTION, NOTES_MARKER, TRUSTED


def body_hash(body):
    return hashlib.sha256((body or "").encode()).hexdigest()[:16]


def trusted(issue):
    """Comments from people with write access. On a public repo anyone can comment,
    so other comments never reach the prompt."""
    return [c for c in issue["comments"] if c["authorAssociation"] in TRUSTED]


def is_notes(comment):
    return comment["body"].lstrip().startswith(NOTES_MARKER)


def ticket_markdown(issue):
    """What the agent reads: the issue and its trusted comments. Prep's notes comments go to
    notes.md instead, so a replaced one never sits next to the latest."""
    parts = [f"# #{issue['number']} {issue['title']}", "", issue["body"] or ""]
    for c in trusted(issue):
        if not is_notes(c):
            parts += ["", f"## Comment by {c['author']['login']}", "", c["body"]]
    return "\n".join(parts) + "\n"


BY_HAND = re.compile(r"\bby hand\b|\bmanual(ly)?\b", re.I)  # marks a criterion no test checks


HEADING = re.compile(r"^#{1,6}\s")


ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*)")


CHECKBOX = re.compile(r"^\s*[-*+]\s+\[[ xX]\]\s")


def criteria(text):
    """A ticket's acceptance criteria: every checkbox item, and every list item under an
    "Acceptance criteria" heading (in the issue or a comment)."""
    found, under = [], False
    for line in text.splitlines():
        if HEADING.match(line):
            under = "acceptance criteria" in line.lower()
            continue
        m = ITEM.match(line)
        if m and (under or CHECKBOX.match(line)) and m.group(1).strip():
            found.append(m.group(1).strip())
    return found


def all_by_hand(text):
    """True when the ticket has acceptance criteria and each says it is checked by hand
    ("by hand", "manual", "manually"): the only case where no test can be written."""
    items = criteria(text)
    return bool(items) and all(BY_HAND.search(c) for c in items)


def tested_criteria(text):
    """A ticket's acceptance criteria a test checks: each one not marked by hand (#514)."""
    return [c for c in criteria(text) if not BY_HAND.search(c)]


CODE = re.compile(r"`([^`]+)`")  # a command written in backticks
ALLOWED = re.compile(r"^\s*Allowed check:\s*(.+)$", re.M | re.I)  # a ticket notes' check line
OWNER = re.compile(r"^\s*Owner check:\s*(.+)$", re.I)  # one only the owner runs (#450)
TICKET_NOTES = "## night-flow ticket notes"  # the first line of prep's notes comment on a ticket
COMMENT = "## Comment by "  # how ticket_markdown() heads each trusted comment
TAG = re.compile(r"\[[^\]]*\]")  # a criterion's tag, such as [by hand] or [slow]


def command_in(text):
    """The first command in backticks in `text`, else ""."""
    m = CODE.search(text)
    return m.group(1) if m else ""


def by_hand_checks(text):
    """Each check of a ticket's `text` only the owner runs, as {criterion, command}, once per
    check: every acceptance criterion marked by hand, its command the one in backticks in it,
    else the one `Allowed check:` line of its ticket notes when they have exactly one, else ""
    (#440); then every `Owner check:` line of its ticket notes, whatever its criterion's tag
    (#450)."""
    allowed = [
        command_in(x) or re.split(r" on |;", x, maxsplit=1)[0].strip()
        for x in ALLOWED.findall(text)
    ]
    other = allowed[0] if len(allowed) == 1 else ""
    found = [
        {"criterion": c, "command": command_in(c) or other}
        for c in criteria(text)
        if BY_HAND.search(c)
    ]
    for c in owner_checks(text):
        if not any(same_check(c, f["criterion"]) for f in found):
            found.append({"criterion": c, "command": command_in(c)})
    return found


def owner_checks(text):
    """The `Owner check:` lines of a ticket's `text` (#450), from its latest ticket notes: a
    trusted comment whose first line is TICKET_NOTES. The issue's own text gives none."""
    notes, inside = [], None
    for line in text.splitlines():
        if line.startswith(COMMENT):
            inside = False  # a comment starts: notes only if its first line says so
        elif inside is False and line.strip():
            inside = line.strip() == TICKET_NOTES
            notes = [] if inside else notes
        elif inside:
            m = OWNER.match(line)
            notes += [m.group(1).strip()] if m else []
    return notes


def same_check(a, b):
    """Whether criteria `a` and `b` name the same check, their tags and case aside."""

    def bare(c):
        return " ".join(TAG.sub(" ", c).split()).strip(" .:").lower()

    return bare(a) == bare(b)


def parent_number(issue):
    """The spec this ticket belongs to: GitHub's parent issue, or a `## Parent` line with #N."""
    if issue.get("parent"):
        return issue["parent"]["number"]
    m = re.search(r"^## Parent\s+#(\d+)", issue.get("body") or "", re.M)
    return int(m.group(1)) if m else None


def missing_spec(spec):
    """Why a ticket whose spec line names `spec`, an issue this repo doesn't have, can't run
    (#507)."""
    return f"spec #{spec} not found in this repo: fix or remove the ticket's spec line"


def tonight_markdown(snap, n):
    """Every ticket in tonight's queue, so an agent knows what its siblings own."""
    lines = [
        "# Tonight's tickets",
        "",
        "Build only your own ticket; the others are built by other agents tonight.",
        "",
    ]
    for t in snap["tickets"]:
        mark = "  <- this ticket" if t == n else ""
        lane = snap.get("lanes", {}).get(str(t), "")
        tag = f" [{lane}]" if lane.startswith("lane:") else ""  # an older night's "#5": its own
        lines.append(f"- #{t} {snap.get('titles', {}).get(str(t), '')}{tag}{mark}")
    return "\n".join(lines) + "\n"


def signed(text):
    """`text` as night-flow posts it on GitHub: it says it is from night-flow, and its last
    line is night-flow's own (#119, #263), never twice."""
    line = ATTRIBUTION
    body = text.rstrip()
    if body.splitlines()[-1:] == [line]:
        return body
    if "night-flow" not in body:
        body += "\n\n— night-flow"
    return f"{body}\n\n{line}"


# what GitHub reads as an issue after a closing keyword: #3, owner/repo#3, an issue's URL, or
# a link ("[#3](url)")
ISSUE_REF = r"(?:[\w.-]+/[\w.-]+)?#\d|https?://\S+/issues/\d|\[[^\]\n]*\]\("
# a GitHub closing keyword before an issue reference ("Fixes #3", "closes: owner/repo#3")
CLOSING = re.compile(rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?={ISSUE_REF})", re.I)


# an @-mention GitHub notifies: a user or an org's team, not an email's "a@b.io" nor a URL's
# "/@name"; a trailing "." or "-" is the sentence's
LOGIN = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
MENTION = re.compile(rf"(?<![\w`@/])@{LOGIN}(?:/[A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?)?")
# Markdown code, a span or a fence, opened and closed by the same run of backticks: GitHub
# reads none of it
CODE_SPAN = re.compile(r"(`+).*?(?<!`)\1(?!`)", re.S)


def quiet(text):
    """Agent-written `text` as night-flow puts it in a PR body (#484 L7): each @-mention in
    backticks, so it notifies no one, and each closing keyword before an issue reference
    broken by "issue", so it closes nothing ("Fixes issue #9"). Code spans stay as written."""
    out, at = [], 0
    for code in CODE_SPAN.finditer(text):
        out += [quiet_words(text[at : code.start()]), code.group(0)]
        at = code.end()
    return "".join([*out, quiet_words(text[at:])])


def quiet_words(text):
    """quiet() of `text` with no code in it."""
    said = MENTION.sub(lambda m: f"`{m.group(0)}`", text)
    return CLOSING.sub(lambda m: f"{m.group(0).rstrip()} issue ", said)


def covered_md(covered):
    """The committed tests that cover each criterion, as the test writer named them and the
    script checked (#514), for a PR body: the ticket's evidence. "" with none."""
    if not covered:
        return ""
    return (
        "No new tests: the test writer found committed tests that cover each criterion, and "
        "night-flow checked each file is on the branch:\n"
        + "\n".join(
            f"- {c['criterion']}: {', '.join(f'`{t}`' for t in c['tests'])}" for c in covered
        )
    )


def ticket_body(n, base, text, images=(), changed=(), partial=False):
    """A ticket PR's body: Closes, the agent's text (pr.md or its done summary) made quiet(),
    the existing tests it changed, its images (kept in the night folder), and the line that
    night-flow opened it. A `partial` ticket's body closes nothing: "Part of" instead, and no
    closing keyword left in the agent's text (#251)."""
    if partial:
        parts = [f"Part of #{n}", quiet(CLOSING.sub("Part of ", text.strip()))]
    else:
        parts = [f"Closes #{n}", quiet(text.strip())]
    if changed:
        parts.append(
            f"Changed existing tests: {', '.join(changed)} (the test writer's own lines are "
            "unchanged)."
        )
    if images:
        names = ", ".join(f"`{name}`" for name in images)
        parts.append(f"Images, kept in the night folder and linked from its report page: {names}.")
    parts.append(f"Opened by night-flow for {base}.")
    return "\n\n".join(p for p in parts if p)


def merged_comment(base, pr, partial=None):
    """The comment on a merged ticket's issue; a `partial` one's says why it stays open, in
    the agents' words made quiet()."""
    text = f"Merged into {base} by {pr}."
    if partial:
        text += f" The issue stays open: the change is partial ({quiet(partial)})."
    return text
