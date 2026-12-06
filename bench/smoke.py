#!/usr/bin/env python3
"""A short real night on a fresh repo made from the bench seed, run before a 0.x.0 night-flow release.

  bench/smoke.py <owner>/<name> [--yes]

Without --yes it prints what it would create and writes nothing. With --yes it creates a public
repo with the seed, a cheap `.night-flow.json` and three tickets labelled for tonight, then prints
the commands that run the night and print its report with this checkout's night-flow, the code
being released. Run it from the checkout you are releasing.

What the night goes through, while every ticket gets that far:
- T2 merges first (test writer, then implementer);
- T3 edits the same function in another lane, at the same time, so it rebases after T2 merges;
- a gate in `.night-flow.json` fails on a ticket until CHANGES.md has a line for it. Nothing else
  asks for that line, so the gate fix agent runs (unless the implementer read the config first).
  Both tickets end up adding a line at the end of CHANGES.md, so the second one's rebase
  conflicts and the rebase agent runs;
- each ticket gets its own review (`ticketReview`), and a fix try if it has findings;
- T10 waits for T2 (blocked by), then stops on its open question;
- the review reads the night, and its fix agent acts on any findings.

Nothing forces findings, so a review fix may not run. A ticket that stops early skips the paths
after it (T2 stopping also keeps T10 from starting). The report shows which paths ran.
"""

import json
import sys

import setup

CHECKOUT = setup.BENCH.parent
NIGHT_FLOW = CHECKOUT / "plugins" / "night-flow" / "bin" / "night-flow"
PLUGIN_JSON = CHECKOUT / "plugins" / "night-flow" / ".claude-plugin" / "plugin.json"
LABEL = "night-flow:tonight"
TICKETS = {  # bench key: tonight's labels besides LABEL, and the smoke's blocked-by links
    "T2": {"labels": ["lane:api"], "blockedBy": []},
    "T3": {"labels": ["lane:cli", "night-flow:tests-off"], "blockedBy": []},
    "T10": {"labels": ["night-flow:tests-off"], "blockedBy": ["T2"]},
}
LABELS = {  # every label TICKETS uses, with its color
    LABEL: "5319e7",
    "lane:api": "1d76db",
    "lane:cli": "1d76db",
    "night-flow:tests-off": "fbca04",
}
# Fails on a ticket branch until CHANGES.md has a line for its issue; any other branch passes.
GATE = (
    'b=$(git branch --show-current); case "$b" in ticket/*) n=${b#ticket/}; n=${n%%-*}; '
    'grep -q "^- #$n " CHANGES.md || { echo "CHANGES.md needs a line for this ticket: '
    '- #$n <what changed>"; exit 1; };; esac'
)
CONFIG = {  # the cheapest settings that still take every path
    "label": LABEL,
    "cap": 2,
    "model": "claude-sonnet-5-5",  # every role: a cheaper model would stop more tickets early
    "maxBudgetUsd": 2,
    "maxFixTries": 1,
    "requiredChecks": ["test"],
    "gates": [GATE],
    "setup": "npm ci",
    "testWriter": True,
    "ticketReview": True,
}
FILES = {".night-flow.json": json.dumps(CONFIG, indent=2) + "\n", "CHANGES.md": "# Changes\n"}


def tickets():
    """The smoke tickets from tickets.json, with the smoke's blocked-by links."""
    by_key = {t["key"]: t for t in setup.plan()[1]}
    return [{**by_key[k], "blockedBy": t["blockedBy"]} for k, t in TICKETS.items()]


def smoke(repo, yes=False):
    picked = tickets()
    print(f"{repo}: a new public repo, the bench seed with:")
    for path, text in FILES.items():
        print(f"  {path}:\n" + "\n".join(f"    {line}" for line in text.splitlines()))
    print("  issues: #1 the spec, then")
    for t in picked:
        labels = ", ".join([LABEL, *TICKETS[t["key"]]["labels"]])
        after = f", blocked by {', '.join(t['blockedBy'])}" if t["blockedBy"] else ""
        print(f"    {t['key']} {t['title']}: {labels}{after}")
    if not yes:
        print(f"Nothing written. Check {repo} is the name you want, then add --yes.")
        return
    number = setup.create(repo, picked, FILES)
    for name, color in LABELS.items():
        setup.run("gh", "label", "create", name, "--color", color, "--force", "-R", repo)
    for key, t in TICKETS.items():
        adds = [x for label in [LABEL, *t["labels"]] for x in ("--add-label", label)]
        setup.run("gh", "issue", "edit", str(number[key]), "-R", repo, *adds)
    print(f"labelled {', '.join(f'#{number[k]}' for k in TICKETS)} for tonight")
    print(commands(repo))


def commands(repo):
    """Which night-flow runs, and the commands that start the night and print its report."""
    version = json.loads(PLUGIN_JSON.read_text())["version"]
    commit = setup.run("git", "-C", str(CHECKOUT), "rev-parse", "--short", "HEAD")
    dirty = setup.run("git", "-C", str(CHECKOUT), "status", "--porcelain", "--", "plugins")
    code = f"night-flow {version} at {commit}" + (", plus uncommitted changes" if dirty else "")
    clone = f"~/bench/{repo.split('/')[1]}"
    return (
        f"\nThe night runs {code}. In a terminal, not inside Claude:\n\n"
        f"gh repo clone {repo} {clone} && cd {clone} && {NIGHT_FLOW} start\n\n"
        f"When it ends, paste the report into the release PR, with the line above:\n\n"
        f"cd {clone} && {NIGHT_FLOW} report"
    )


def main(argv):
    yes = "--yes" in argv
    args = [a for a in argv if a != "--yes"]
    if len(args) != 1 or args[0].count("/") != 1:
        sys.exit(__doc__)
    smoke(args[0], yes=yes)


if __name__ == "__main__":
    main(sys.argv[1:])
