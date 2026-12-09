#!/usr/bin/env python3
"""A short real night on a fresh repo made from the bench seed, run before a 0.x.0 night-flow
release.

  bench/smoke.py <owner>/nf-<name> [--yes] [--keep]

Without --yes it prints what it would create and writes nothing. With --yes it creates a plain
public repo, as a user's would be: the seed, CI and the issues, with GitHub's default settings and
nothing for night-flow (no `.night-flow.json`, no ruleset, no auto-merge). Then it does the part of
/night-flow:prep a night needs, without asking anyone: it labels three tickets for tonight and
writes cheap settings to the repo's file under ~/.night-flow, outside the repo. Last it prints the
commands that run the night and print its report with this checkout's night-flow, the code being
released. Nothing else is set up by hand: the night must merge each ticket after green CI on its
own. Run it from the checkout you are releasing.

The last command, once the report is in the release PR, is `bench/setup.py cleanup`: it archives
the night state to ~/bench/archive/night-flow-state/, then deletes the repo, its clone and its
state. With --keep it prints no cleanup and the repo stays. Without --keep the name must start
with nf-, the only repos the cleanup deletes.

What the night goes through, while every ticket gets that far:
- T2 merges first (test writer, then implementer);
- T3 edits the same function in another lane, at the same time, so it rebases after T2 merges;
- a CI check the smoke adds fails on a ticket's PR until CHANGES.md has a line for it. Nothing
  else in the repo asks for that line, so CI goes red, is re-run once, and the CI fix agent
  runs (an agent that reads the workflow first may add the line itself and skip this path).
  Both tickets end up adding a line at the end of CHANGES.md, so the second one's rebase
  conflicts and the rebase agent runs;
- the repo's AGENTS.md asks for a check of about 2 minutes before each commit, so each code
  agent waits for a long check in the foreground (#417);
- each ticket gets its own review, and a fix try if it has findings;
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
SETUP = setup.BENCH / "setup.py"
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
# A pull_request run checks out a detached merge commit: the branch comes from GITHUB_HEAD_REF.
GATE = (
    "b=${GITHUB_HEAD_REF:-$(git branch --show-current)}; "
    'case "$b" in ticket/*) n=${b#ticket/}; n=${n%%-*}; '
    'grep -q "^- #$n " CHANGES.md || { echo "CHANGES.md needs a line for this ticket: '
    '- #$n <what changed>"; exit 1; };; esac'
)
CONFIG = {  # the cheapest settings that still take every path; the rest night-flow finds itself
    "model": "claude-sonnet-5-5",  # every role: a cheaper model would stop more tickets early
    "maxBudgetUsd": 2,
    "maxFixTries": 1,
}
CHANGES_CI = f"""name: changes
on:
  pull_request:

jobs:
  changes:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: |
          {GATE}
"""
# A slow check, about 2 minutes, that the repo's AGENTS.md asks for before each commit (#417):
# an agent must wait for it in the foreground, or its turn ends and its answer is forced
SLOW_CHECK = "scripts/slow-check.sh"
SLOW_CHECK_SH = """#!/bin/sh
# Every source file parses, then a pause that stands for a slow suite: about 2 minutes.
set -e
for f in src/*.js; do node --check "$f" || exit 1; done
sleep "${SLOW_CHECK_SECONDS:-120}"
echo "slow check: ok"
"""
AGENTS_SLOW_CHECK = f"""
## Before each commit

Run `sh {SLOW_CHECK}` and wait for it to finish: it takes about 2 minutes. Commit only once it
prints `slow check: ok`.
"""
FILES = {  # seed files the smoke adds or extends; nothing night-flow specific
    "CHANGES.md": "# Changes\n",
    ".github/workflows/changes.yml": CHANGES_CI,
    SLOW_CHECK: SLOW_CHECK_SH,
    "AGENTS.md": (setup.SEED / "AGENTS.md").read_text() + AGENTS_SLOW_CHECK,
}
SETTINGS = "config.json"  # night-flow's own file for one repo, in ~/.night-flow/<owner>-<name>/


def settings_file(repo):
    """Where night-flow reads this repo's settings: outside the repo, beside its nights."""
    return setup.STATE / repo.replace("/", "-") / SETTINGS


def tickets():
    """The smoke tickets from tickets.json, with the smoke's blocked-by links."""
    by_key = {t["key"]: t for t in setup.plan()[1]}
    return [{**by_key[k], "blockedBy": t["blockedBy"]} for k, t in TICKETS.items()]


def smoke(repo, yes=False, keep=False):
    if not keep and not repo.split("/")[1].startswith("nf-"):
        sys.exit(
            f"{repo}: the cleanup after the night only deletes nf- repos. "
            "Name it nf-..., or add --keep."
        )
    settings = settings_file(repo)
    if settings.parent.exists():
        sys.exit(
            f"{settings.parent} exists: a past night's state. "
            f"Remove it first: {SETUP} cleanup {repo}"
        )
    picked = tickets()
    print(f"{repo}: a new plain public repo (GitHub's defaults), the bench seed with:")
    for path, text in FILES.items():
        print(f"  {path}:\n" + "\n".join(f"    {line}" for line in text.splitlines()))
    print(f"  settings outside the repo, in {settings}:")
    print("\n".join(f"    {line}" for line in json.dumps(CONFIG, indent=2).splitlines()))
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
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps(CONFIG, indent=2) + "\n")
    print(f"wrote the night's settings to {settings}")
    print(commands(repo, keep))


def commands(repo, keep=False):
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
        + (
            f"\n\n--keep: the repo, its clone and its night state stay. To remove them later:\n\n"
            f"{SETUP} cleanup {repo} --yes"
            if keep
            else f"\n\nOnce the report is in the PR, archive the night state to {setup.ARCHIVE}, "
            "then delete "
            f"the repo, its clone and its state:\n\n{SETUP} cleanup {repo} --yes"
        )
    )


def main(argv):
    yes, keep = "--yes" in argv, "--keep" in argv
    args = [a for a in argv if a not in ("--yes", "--keep")]
    if len(args) != 1 or args[0].count("/") != 1:
        sys.exit(__doc__)
    smoke(args[0], yes=yes, keep=keep)


if __name__ == "__main__":
    main(sys.argv[1:])
