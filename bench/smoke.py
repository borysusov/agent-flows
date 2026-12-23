#!/usr/bin/env python3
"""A short real night on a fresh repo made from the bench seed, forced through night-flow's hard
paths. Run before a 0.x.0 night-flow release.

  bench/smoke.py <owner>/nf-<name> [--yes] [--keep]   make the repo and print the commands to run
  bench/smoke.py cut <owner>/nf-<name>                run the night's first part, then cut it off
  bench/smoke.py check <owner>/nf-<name>              after the nights: which paths ran

Without --yes the first one prints what it would create and writes nothing. With --yes it creates
a public repo: the seed, CI and the issues, with GitHub's default settings and nothing for
night-flow. Then it does the part of /night-flow:prep a night needs, without asking anyone: it
labels five tickets for tonight and writes cheap settings to the repo's file under ~/.night-flow,
outside the repo. Last it prints the commands, in order, that run the nights with this checkout's
night-flow, check them and clean up. Run it from the checkout you are releasing.

The paths, each with its cause:
- red CI: a check on #2's PR wants a line in CHANGES.md with that PR's number, which no agent can
  know before the PR is open. So it fails, fails again on its re-run, and the CI fix agent runs;
- the night branch moves while a ticket is in CI: once that check passes, a job of the same CI run
  pushes a line of its own to CHANGES.md on the night branch, and ends when GitHub shows the
  conflict. So #2 is rebased, and the rebase agent runs;
- a night cut off mid-ticket: `cut` starts the night, and stops it as Ctrl+C does when the night's
  events show #3's PR opened. Then you resume it, and #3 starts again with a new PR. Only this
  comes from outside the repo: nothing in a repo can stop a process on this machine;
- a merge GitHub refuses: CI on #3's PR opens a review thread there that nobody resolves, and
  `cut` adds a ruleset to the night branch that wants every thread resolved. It can't be there
  sooner: it would refuse the push that moves the night branch for #2. So #3 stops, and the night
  goes on to #4, which stops on its open question. #5 is blocked by #3 and never starts;
- a ticket that waits for another: #6 is blocked by #2, whose issue stays open until the owner
  merges the night PR. So #6 starts because #2 merged tonight, and is built on its work;
- a second night while the first night PR is open: a second start must start none of these.

Also, the repo's AGENTS.md asks for a check of about 2 minutes before each commit, so each agent
that commits waits for a long check in the foreground (#417).

Cost and time, an estimate until a smoke night has run: 16 to 23 agent runs. In a real night
on the default, larger model most runs cost $0.25 to $0.55, so expect $4 to $10 here, and 1 to 1.5
hours, nearly all of it the first night's. The second night runs no agent.

`check` reads the nights' events and GitHub, never an agent's words, and exits 1 when a path did
not run. A ticket that stops early skips its later paths, and `check` says so.

The last command, once the report is in the release PR, is `bench/setup.py cleanup`: it archives
the night state to ~/bench/archive/night-flow-state/, then deletes the repo, its clone and its
state, and nothing else. With --keep they stay. Without --keep the name must start with nf-, the
only repos the cleanup deletes.
"""

import json
import sys

import setup
import smoke_cut
import smoke_paths

CHECKOUT = setup.BENCH.parent
NIGHT_FLOW = CHECKOUT / "plugins" / "night-flow" / "bin" / "night-flow"
SETUP, SMOKE = setup.BENCH / "setup.py", setup.BENCH / "smoke.py"
PLUGIN_JSON = CHECKOUT / "plugins" / "night-flow" / ".claude-plugin" / "plugin.json"
TONIGHT = "night-flow:tonight"
TICKETS = {  # tonight's tickets: their bench keys and the smoke's own blocked-by links
    "T2": [],  # red CI, then the night branch moves under it
    "T3": [],  # the night is cut off in its CI; GitHub refuses its merge
    "T10": [],  # stops on its open question: the night went on after T3
    "T6": ["T3"],  # never starts, so it keeps its label for the second night
    "T1": ["T2"],  # starts once T2 merged, on a night branch with its work
}
# a new repo numbers its issues in order, the spec first: its CI can name a ticket's branch
NUMBER = {key: n for n, key in enumerate(TICKETS, 2)}
RED, REFUSED, WAITING = NUMBER["T2"], NUMBER["T3"], NUMBER["T1"]
LABELS = {TONIGHT: "5319e7", "night-flow:stopped": "b60205"}  # both must exist at a night's start
MOVED = "Changes: a line from outside the night"  # the message of the commit CI pushes
CONFIG = {  # the cheapest settings that still take every path; the rest are the defaults
    "model": "claude-sonnet-5-5",  # every role: a cheaper model would stop more tickets early
    "maxBudgetUsd": 2,
    "setup": "npm ci",
}
# fails on a PR until CHANGES.md has a line with its number
GATE = """\
grep -q "^- PR #$PR:" CHANGES.md && exit 0
echo "CHANGES.md needs a line for this pull request: - PR #$PR: <what changed>"
exit 1
"""
# pushes a line to the PR's base branch, once, then ends when GitHub shows the PR's conflict
MOVE = f"""\
line="- A line from outside the night"
grep -qF -- "$line" CHANGES.md && exit 0
echo "$line" >> CHANGES.md
git config user.name smoke
git config user.email smoke@example.invalid
git commit -qam "{MOVED}"
git push -q origin "HEAD:refs/heads/$BASE"
for look in $(seq 60); do
  state=$(gh pr view "$PR" -R "$REPO" --json mergeable --jq .mergeable)
  [ "$state" = CONFLICTING ] && exit 0
  sleep 5
done
echo "GitHub doesn't show a conflict on this pull request: $state"
exit 1
"""
# opens one review thread on the PR, on the first changed line of its first file still there
THREAD = r"""pulls="repos/$REPO/pulls/$PR"
[ "$(gh api "$pulls/comments" --jq length)" = 0 ] || exit 0
at=$(gh api "$pulls/files" --jq '[.[] | select(.status != "removed" and .patch)][0]
  | "\(.filename) \(.patch | capture("\\+(?<line>[0-9]+)").line)"')
gh api "$pulls/comments" -f body="A thread that stays open: the merge must wait for it." \
  -f commit_id="$HEAD" -f path="${at% *}" -F line="${at##* }" -f side=RIGHT --silent
"""


def step(script):
    """`script` as the text of a workflow step's `run: |`."""
    return "".join(f"          {line}\n" for line in script.splitlines())


CHANGES_CI = f"""\
# Each line of CHANGES.md starts with its pull request's number, so it can only be written once the
# pull request is open: this check is red until then.
name: changes
on:
  pull_request:

jobs:
  changes:
    if: github.head_ref == 'ticket/{RED}'
    runs-on: ubuntu-latest
    env:
      PR: ${{{{ github.event.number }}}}
    steps:
      - uses: actions/checkout@v4
      - run: |
{step(GATE)}
  outside:
    needs: changes
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions:
      contents: write
      pull-requests: read
    env:
      BASE: ${{{{ github.base_ref }}}}
      GH_TOKEN: ${{{{ github.token }}}}
      PR: ${{{{ github.event.number }}}}
      REPO: ${{{{ github.repository }}}}
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{{{ github.base_ref }}}}
      - run: |
{step(MOVE)}"""
THREAD_CI = f"""\
name: thread
on:
  pull_request:

jobs:
  thread:
    if: github.head_ref == 'ticket/{REFUSED}'
    runs-on: ubuntu-latest
    permissions:
      pull-requests: write
    env:
      GH_TOKEN: ${{{{ github.token }}}}
      HEAD: ${{{{ github.event.pull_request.head.sha }}}}
      PR: ${{{{ github.event.number }}}}
      REPO: ${{{{ github.repository }}}}
    steps:
      - run: |
{step(THREAD)}"""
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
    ".github/workflows/thread.yml": THREAD_CI,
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
    return [{**by_key[k], "blockedBy": blockers} for k, blockers in TICKETS.items()]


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
    print(f"{repo}: a new public repo (GitHub's default settings), the bench seed with:")
    for path, text in FILES.items():
        print(f"  {path}:\n" + "\n".join(f"    {line}" for line in text.splitlines()))
    print(f"  settings outside the repo, in {settings}:")
    print("\n".join(f"    {line}" for line in json.dumps(CONFIG, indent=2).splitlines()))
    print("  issues: #1 the spec, then")
    for t in picked:
        after = (
            f", blocked by {', '.join(f'#{NUMBER[b]}' for b in t['blockedBy'])}"
            if t["blockedBy"]
            else ""
        )
        print(f"    #{NUMBER[t['key']]} {t['title']}: {TONIGHT}{after}")
    if not yes:
        print(f"Nothing written. Check {repo} is the name you want, then add --yes.")
        return
    number = setup.create(repo, picked, FILES)
    if number != NUMBER:
        sys.exit(f"the tickets are {number}, but the repo's CI expects {NUMBER}")
    for name, color in LABELS.items():
        setup.run("gh", "label", "create", name, "--color", color, "--force", "-R", repo)
    for n in NUMBER.values():
        setup.run("gh", "issue", "edit", str(n), "-R", repo, "--add-label", TONIGHT)
    print(f"labelled {', '.join(f'#{n}' for n in NUMBER.values())} for tonight")
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps(CONFIG, indent=2) + "\n")
    print(f"wrote the night's settings to {settings}")
    print(commands(repo, keep))


def commands(repo, keep=False):
    """Which night-flow runs, and the commands that run the nights, check them and clean up."""
    version = json.loads(PLUGIN_JSON.read_text())["version"]
    commit = setup.run("git", "-C", str(CHECKOUT), "rev-parse", "--short", "HEAD")
    dirty = setup.run("git", "-C", str(CHECKOUT), "status", "--porcelain", "--", "plugins")
    code = f"night-flow {version} at {commit}" + (", plus uncommitted changes" if dirty else "")
    clone = f"~/bench/{repo.split('/')[1]}"
    start, cleanup = f"cd {clone} && {NIGHT_FLOW} start", f"{SETUP} cleanup {repo} --yes"
    end = (
        f"--keep: the repo, its clone and its night state stay. To remove them later:\n\n{cleanup}"
        if keep
        else f"Once both are in the PR, archive the night state to {setup.ARCHIVE}, then delete "
        f"the repo, its clone and its state:\n\n{cleanup}"
    )
    return (
        f"\nThe nights run {code}. In a terminal, not inside Claude, one at a time, each once the "
        "one before it ended. A night with a stopped ticket exits 1, and this one stops two.\n\n"
        f"gh repo clone {repo} {clone}\n\n"
        f"The night, cut off once #{REFUSED}'s PR is open:\n\n{SMOKE} cut {repo}\n\n"
        f"The rest of it:\n\n{start} --resume\n\n"
        f"A second night, with the first night PR left open:\n\n{start}\n\n"
        f"Which paths ran:\n\n{SMOKE} check {repo}\n\n"
        "Paste what it prints, and the report it names, into the release PR, with the line above "
        f"that says which night-flow ran.\n\n{end}"
    )


def check(repo):
    """Say for each hard path whether the nights on `repo` took it; exit 1 when one is missing."""
    found = smoke_paths.nights(repo)
    if not found:
        sys.exit(f"{setup.STATE / repo.replace('/', '-')} has no night yet")
    tickets = {"red": RED, "refused": REFUSED, "waiting": WAITING, "moved": MOVED}
    lines, every = smoke_paths.verdicts(repo, tickets, found)
    print("\n".join(lines))
    print(f"\nThe first night's report: {found[0] / 'report.md'}")
    if not every:
        sys.exit(1)


def is_repo(name):
    return name.count("/") == 1


def main(argv):
    after = {"cut": lambda repo: smoke_cut.cut(repo, REFUSED, NIGHT_FLOW), "check": check}
    if len(argv) == 2 and argv[0] in after and is_repo(argv[1]):
        return after[argv[0]](argv[1])
    yes, keep = "--yes" in argv, "--keep" in argv
    args = [a for a in argv if a not in ("--yes", "--keep")]
    if len(args) != 1 or not is_repo(args[0]):
        sys.exit(__doc__)
    smoke(args[0], yes=yes, keep=keep)


if __name__ == "__main__":
    main(sys.argv[1:])
