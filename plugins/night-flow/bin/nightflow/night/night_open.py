"""Opening a night: what it checks and sets up before its first ticket."""

import datetime
import sys
import threading
from pathlib import Path

from .. import process
from ..core import NIGHT_START_REFS, QUEUE_FIELDS, QUEUE_LIMIT, TONIGHT, night_start_tag
from ..folder.kept_work import KeptWork
from ..folder.tickets import Tickets
from ..git import worktrees
from ..git.worktrees import exclude_worktree_extras
from ..github.issues import body_hash, parent_number
from ..github.preflight import (
    LAPTOP,
    PreflightOf,
    failures_text,
    known_failures,
    read_default_ci,
    run_preflight,
)
from ..github.repo_facts import protection_checks
from ..kinds import StopKind
from ..settings import add_checks, settings_lines
from .queue_rules import lane_label

# origin's branches and night-flow's own tags: never all tags, since a tag the owner moved on
# GitHub (v1, latest) makes `git fetch --tags` fail with "would clobber existing tag" (#387)
FETCH_NIGHT_REFS = (
    "git",
    "fetch",
    "origin",
    "+refs/heads/*:refs/remotes/origin/*",
    NIGHT_START_REFS,
)


class NightOpen:
    """Opening a night: the preflight, its night branch and the queue as it started (`snap`,
    None until open()), the checks branch protection requires, and what already fails on the
    default branch. Given its lines, its view, GitHub, its folder and its settings (a NightOf)."""

    def __init__(self, say, view, github, folder, of):
        self.say, self.view, self.github, self.folder, self.of = say, view, github, folder, of
        self.snap = None  # the queue as the night started (open()): its tickets and texts
        self.known = None  # what fails on the default branch, as the preflight read it

    def greet(self, merged=None):
        """The night's first lines: where its log and report are, how to stop it, its settings;
        with `merged` (a count, not None) it continues a cut-off night. An earlier start's report
        goes: that night is not done."""
        of, folder, say = self.of, self.folder, self.say
        # on a terminal one line, then the live board, whose header has the rest; night.log
        # and piped output get every line
        plain = not self.view.live
        say.log(f"log: {folder.log}; state and report in {folder.path}", plain)
        say.log("Ctrl+C stops the night", plain)
        for line in settings_lines(of.cfg, of.sources, of.repo):
            say.log(line, plain)
        if not plain:
            self.view.print(
                f"log and report: {folder.path} · settings: `night-flow config --v1` · "
                "Ctrl+C stops the night"
            )
        folder.drop_report()
        if merged is not None:
            snap = folder.read_snapshot()
            say.warn(f"continuing the night of {of.date} ({merged}/{len(snap['tickets'])} merged)")

    def preflight(self):
        """Before any agent runs: stop the night if it can't work, one line each; warn about
        what might hurt it, and go on (#112)."""
        of = self.of
        checked = PreflightOf(
            of.repo, of.date, of.default, of.cfg, of.methods, worktrees.repo_top(), Path.home()
        )
        found = run_preflight(checked, self.github, process.run)
        for line in found.warnings:
            self.say.warn(f"WARNING: {line}", kind=None if line == LAPTOP else StopKind.CONFIG)
        if found.stops:
            sys.exit("\n".join(f"STOP: {line}" for line in found.stops))
        if found.ci_names:
            self.say.log(f"CI: {', '.join(found.ci_names)}")
        self.known = found.known

    def protection(self):
        """Add the checks classic branch protection requires on the night branch, once it
        exists, to those a ruleset and the per-repo file name: the night waits for each before
        it merges (#106)."""
        base = self.of.base
        found = protection_checks(self.of.repo, base, self.github)
        if add_checks(self.of.cfg, self.of.sources, found, "branch protection"):
            self.say.log(f"branch protection on {base} requires: {', '.join(found)}")

    def kept_work(self):
        """{number: record} of the tickets in tonight's queue whose work an earlier night kept
        (#448): the ticket flow picks each up from it."""
        tonight = {str(n) for n in (self.snap or {}).get("tickets", [])}
        found = KeptWork(self.folder.kept_work, threading.Lock()).all()
        return {k: r for k, r in found.items() if k in tonight}

    def open(self):
        """The night branch, made from the default branch unless an earlier start made it, and
        the queue as the night started, read once per night. Return it (also `snap`)."""
        base, date = self.of.base, self.of.date
        process.run(*FETCH_NIGHT_REFS)
        reused = bool(process.run("git", "ls-remote", "--heads", "origin", base))
        if reused:
            self.say.log(f"reusing {base}", not self.view.live)
            self.start_tag()  # the tags were just fetched
        else:
            sha = process.run("git", "rev-parse", f"origin/{self.of.default}")
            # --atomic: both or neither, as a tag alone would look like a night begun
            process.run(
                "git",
                "push",
                "--no-verify",  # no owner's hook (#464)
                "--atomic",
                "origin",
                f"{sha}:refs/tags/{night_start_tag(date)}",
                f"{sha}:refs/heads/{base}",
            )
            self.say.log(
                f"created {base} and tag {night_start_tag(date)} at {sha[:7]}", not self.view.live
            )
        process.run(*FETCH_NIGHT_REFS)
        exclude_worktree_extras()
        # a night that started (its branch, a Ticket in results.json) had its queue: one read now is
        # another. Its pid alone is no Ticket: it is written before the preflight
        recorded = Tickets.read(self.folder.results).items()
        if not self.folder.started() and not reused and not recorded:
            self.folder.write_snapshot(self.queue_snapshot())
        self.snap = self.folder.strict_snapshot()
        if self.snap is None:
            sys.exit(
                f"STOP: the night's queue ({self.folder.snapshot}) is missing or can't "
                f"be read, so the night of {date} can't go on: `night-flow start --v1` starts a "
                "new night, with its own id and branch, from the queue as GitHub has it now"
            )
        return self.snap

    def start_tag(self):
        """A night branch an earlier start made: its night start tag must be there too, or the
        night's review would find out only after every ticket ran (#322). Stop before any."""
        base, tag = self.of.base, night_start_tag(self.of.date)
        try:
            process.run("git", "rev-parse", "--verify", f"{tag}^{{commit}}")
        except RuntimeError:
            sys.exit(
                f"STOP: tag {tag} is missing, though {base} exists: the night's review would "
                f"have no start to diff from. Push the tag at the commit {base} started from, "
                f"or delete {base} to start the night afresh"
            )

    def queue_snapshot(self):
        """Tonight's queue as GitHub has it now: its tickets, and each one's text, lane:*
        label ("" with none) and the spec its `## Parent` line names, if any (#507): a later
        edit to its text stops it anyway."""
        issues = self.github.json(
            "issue",
            "list",
            "--state",
            "open",
            "--label",
            TONIGHT,
            "--json",
            QUEUE_FIELDS,
            "--limit",
            str(QUEUE_LIMIT),
        )
        for i in issues:
            i["labels"] = [x["name"] for x in i["labels"]]
        return {
            "started": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tickets": sorted(i["number"] for i in issues),
            "bodies": {str(i["number"]): body_hash(i["body"]) for i in issues},
            "titles": {str(i["number"]): i["title"] for i in issues},
            "lanes": {str(i["number"]): lane_label(i["labels"]) for i in issues},
            "specLines": {
                str(i["number"]): parent_number({"body": i["body"]})
                for i in issues
                if parent_number({"body": i["body"]})
            },
        }

    def known_failures(self):
        """What already fails on the default branch, from its latest commit's CI as the
        preflight read it (no tests run here, #262), into the night's folder: each agent's
        prompt and worktree get it (#254), and the CI wait reads the names (#322). Recorded
        once, when the night first opens: on a resumed night, a check that went red since is no
        failure from before it. GitHub not answering lists nothing and records nothing, so a
        resumed night asks again."""
        if self.folder.read_failing_checks() is not None:
            return
        try:
            failed = self.known
            if failed is None:  # the preflight couldn't read it: ask again
                failed = known_failures(read_default_ci(self.of.repo, self.of.default, self.github))
        except RuntimeError as e:
            self.say.log(
                f"the last CI run on {self.of.default} is unknown: {e}", kind=StopKind.GITHUB
            )
            return
        text = failures_text(self.of.default, failed)
        self.folder.write_failing(text, [name for name, _ in failed])
        if text:
            self.say.log(text.strip(), not self.view.live)
