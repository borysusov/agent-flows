"""A ticket's text as the agents read it, its acceptance criteria, and a PR's body."""

import hashlib
import re

from .core import ATTRIBUTION, IMAGE_TYPES, MAX_IMAGE, NOTES_MARKER, TRUSTED, handoff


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
        lines.append(
            f"- #{t} {snap.get('titles', {}).get(str(t), '')} [{snap.get('lanes', {}).get(str(t), 'default')}]{mark}"
        )
    return "\n".join(lines) + "\n"


def evidence(wt):
    """The ticket agent's images to publish, and a note for each other file in its evidence
    folder: only plain image files up to MAX_IMAGE go out."""
    folder = wt / handoff("evidence")
    images, left = [], []
    for f in sorted(folder.iterdir()) if folder.is_dir() else []:
        if f.is_symlink() or not f.is_file() or f.suffix.lower() not in IMAGE_TYPES:
            left.append(f"{f.name} (not an image)")
        elif f.stat().st_size > MAX_IMAGE:
            left.append(f"{f.name} (over {MAX_IMAGE // 2**20} MB)")
        else:
            images.append(f)
    return images, left


def link_evidence(text, urls):
    """pr.md with each `evidence/<file>` link (also `./evidence/`, `.night-flow/evidence/`)
    replaced by that file's URL on the assets branch."""
    for name, url in urls.items():
        text = re.sub(
            r"(?<![\w./-])(?:\.night-flow/|\./)?evidence/" + re.escape(name) + r"(?![\w-]|\.\w)",
            lambda m, url=url: url,
            text,
        )
    return text


def signed(text, attribution=None):
    """`text` as night-flow posts it on GitHub: it says it is from night-flow, and its last
    line is the repo's attribution line (`attribution`), or night-flow's own (#119)."""
    line = attribution or ATTRIBUTION
    body = text.rstrip()
    if body.splitlines()[-1:] == [line]:
        return body
    if "night-flow" not in body:
        body += "\n\n— night-flow"
    return f"{body}\n\n{line}"


def ticket_body(n, base, text, left=(), changed=(), timing=""):
    """A ticket PR's body: Closes, the agent's text (pr.md or its done summary), a solo
    ticket's machine, the existing tests it changed, the evidence left out, and the line that
    night-flow opened it."""
    parts = [f"Closes #{n}", text.strip(), timing]
    if changed:
        parts.append(
            f"Changed existing tests: {', '.join(changed)} (none of the test writer's lines)."
        )
    if left:
        parts.append(f"Not published from `{handoff('evidence')}/`: {', '.join(left)}.")
    parts.append(f"Opened by night-flow for {base}.")
    return "\n\n".join(p for p in parts if p)
