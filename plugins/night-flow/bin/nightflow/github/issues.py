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


CODE = re.compile(r"`([^`]+)`")  # a command written in backticks
ALLOWED = re.compile(r"^\s*Allowed check:\s*(.+)$", re.M | re.I)  # a ticket notes' check line
OWNER = re.compile(r"^\s*Owner check:\s*(.+)$", re.M | re.I)  # one only the owner runs (#450)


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
    for c in (x.strip() for x in OWNER.findall(text)):
        cmd = command_in(c)
        if not any(c == f["criterion"] or (cmd and cmd == f["command"]) for f in found):
            found.append({"criterion": c, "command": cmd})
    return found


def parent_number(issue):
    """The spec this ticket belongs to: GitHub's parent issue, or a `## Parent` line with #N."""
    if issue.get("parent"):
        return issue["parent"]["number"]
    m = re.search(r"^## Parent\s+#(\d+)", issue.get("body") or "", re.M)
    return int(m.group(1)) if m else None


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


# a GitHub closing keyword before an issue reference ("Fixes #3", "closes: owner/repo#3")
CLOSING = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?=(?:[\w.-]+/[\w.-]+)?#\d)", re.I
)


# an @-mention GitHub notifies: a user or an org's team, not an email's "a@b.io"
MENTION = re.compile(r"(?<![\w`@])@[A-Za-z0-9][A-Za-z0-9-]*(?:/[A-Za-z0-9][\w.-]*)?")
CODE_SPAN = re.compile(r"(```.*?```|`[^`\n]*`)", re.S)  # Markdown code: GitHub reads none of it


def quiet(text):
    """Agent-written `text` as night-flow puts it in a PR body (#484 L7): each @-mention in
    backticks, so it notifies no one, and each closing keyword before an issue reference
    broken by "issue", so it closes nothing ("Fixes issue #9"). Code spans stay as written."""
    parts = CODE_SPAN.split(text)
    for i in range(0, len(parts), 2):  # the even parts are outside code
        said = MENTION.sub(lambda m: f"`{m.group(0)}`", parts[i])
        parts[i] = CLOSING.sub(lambda m: f"{m.group(0).rstrip()} issue ", said)
    return "".join(parts)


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
    """The comment on a merged ticket's issue; a `partial` one's says why it stays open."""
    text = f"Merged into {base} by {pr}."
    if partial:
        text += f" The issue stays open: the change is partial ({partial})."
    return text
