"""The handoff files of a worktree: what the script writes there for its agents, and reads back
for a PR."""

import shutil

from .. import process
from ..core import ISSUE_GONE, MAX_BODY, SPEC_FIELDS, TICKET_FIELDS, handoff
from ..git.existing_lines import changes_lines_at
from ..git.protected_lines import protected_md
from ..git.which_tests import edited_tests
from ..github.issues import (
    body_hash,
    covered_md,
    is_notes,
    missing_spec,
    parent_number,
    ticket_body,
    ticket_markdown,
    tonight_markdown,
    trusted,
)
from ..kinds import StopKind
from ..stops import GitHubError, Reason


class TicketFiles:
    """The handoff files of a worktree that every later agent on it may read, each written here
    only (the ticket, its spec, tonight's queue, the failures before tonight, the night's merged
    tickets, the test writer's lines and its answer to a test-wrong, the existing tests it
    changed), and what it reads back for a PR (its body, its images). A file only one step reads
    is that step's brief's (brief.Brief)."""

    def __init__(self, say, github, folder, tickets, base):
        self.say, self.github, self.folder, self.tickets = say, github, folder, tickets
        self.base = base  # the night branch

    def write_ticket(self, n, wt, snap):
        """Write the ticket for the agent into the worktree. Return a reason to stop if the
        issue text changed after tonight's snapshot `snap` (it was reviewed before, not after)."""
        issue = self.github.json("issue", "view", str(n), "--json", TICKET_FIELDS)
        was = snap.get("bodies", {}).get(str(n))
        if was and was != body_hash(issue["body"]):
            return Reason(
                StopKind.EDITED, "the issue text changed after the night started; review it again"
            )
        (wt / handoff("ticket")).parent.mkdir(exist_ok=True)
        (wt / handoff("ticket")).write_text(ticket_markdown(issue))
        problem = self.write_spec(wt, parent_number(issue))
        if problem:
            return problem
        (wt / handoff("tonight")).write_text(tonight_markdown(snap, n))
        self.give_baseline(wt)
        return None

    def protected_tests(self, wt, tests):
        """The test writers' lines (`tests`), which no later agent may change, into the
        worktree `wt` for its agents to read."""
        (wt / handoff("protected-tests")).write_text(protected_md(tests))

    def test_answer(self, wt, complaint, reply):
        """The test writer's `reply` to an agent's `complaint` that its test is wrong, once a
        ticket: every agent after it reads it (#373)."""
        (wt / handoff("test-answer")).write_text(f"{complaint}\n\n{reply[0].upper()}{reply[1:]}\n")

    def give_baseline(self, wt):
        """The default branch's failures before tonight, if any, into the worktree `wt`."""
        found = self.folder.read_failing_note()
        if found:
            (wt / handoff("already-failing")).parent.mkdir(exist_ok=True)
            (wt / handoff("already-failing")).write_text(found)

    def write_spec(self, wt, spec):
        """The spec the ticket belongs to, with trusted comments, as .night-flow/spec.md, and
        prep's shared decisions (its latest trusted comment starting with NOTES_MARKER) as
        .night-flow/notes.md. Return a reason to stop if this repo has no issue `spec`
        (#507); GitHub down raises as for any call."""
        if not spec:
            return None
        try:
            issue = self.github.json("issue", "view", str(spec), "--json", SPEC_FIELDS)
        except GitHubError as e:
            if not ISSUE_GONE.search(str(e)):
                raise
            return Reason(StopKind.NOT_STARTED, missing_spec(spec))
        (wt / handoff("spec")).write_text(ticket_markdown(issue))
        notes = [c["body"] for c in trusted(issue) if is_notes(c)]
        if notes:
            (wt / handoff("notes")).write_text(notes[-1].strip() + "\n")
        return None

    def pr_body(self, n, wt, summary, changed=(), partial="", review=""):
        """The PR body from the agent's pr.md, or without one from its done summary, listing
        its images, which stay in the night folder. `changed`: existing tests it changed;
        `partial`: why the ticket is only partly done, if it is; `review`: the ticket review's
        message, folded under the text; the committed tests that cover the ticket, if the test
        writer named them (#514), as its evidence."""
        pr = wt / handoff("pr")
        images = self.keep_images(n, wt)
        text = cut_body(pr.read_text() if pr.is_file() else summary)
        covered = covered_md(self.tickets.get(n).get("coveredBy", []))
        text = f"{text.strip()}\n\n{covered}" if covered else text
        if review.strip():
            text = (
                text.strip()
                + "\n\n<details><summary>Ticket review, first look: no finding it lists stands, "
                + f"or the PR would not be open</summary>\n\n{cut_body(review.strip())}"
            )
            text += "\n\n</details>"
        return ticket_body(n, self.base, text, images, changed, bool(partial))

    def keep_images(self, n, wt):
        """Copy the agent's evidence files to the night folder (images/<n>/), where the report
        page links them; return their names. Nothing is pushed: night-flow pushes only night/*
        and ticket/* branches."""
        folder = wt / handoff("evidence")
        files = (
            [f for f in sorted(folder.iterdir()) if f.is_file() and not f.is_symlink()]
            if folder.is_dir()
            else []
        )
        if files:
            kept = self.folder.images_of(n)
            kept.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copyfile(f, kept / f.name)
        return [f.name for f in files]

    def changed_tests(self, n, wt, start, protected):
        """Existing tests this ticket changed: the test files (by path, or named in the test
        writer's lines `protected`) that held tests where the ticket's own commits begin, and
        a line of which those commits removed or changed, by any agent: the test writer fixing
        its test (#373), the build (none of the test writer's lines: broken() checked). A test
        file the ticket added is none, and so is one it only added lines to (#452). Its
        commits begin where the branch meets the night branch, after a rebase too (another
        ticket's change isn't its own), else at `start`, where its work began. Recorded for
        the report, written for the ticket review, and returned for the PR body."""
        meet = process.try_run("git", "merge-base", "HEAD", f"origin/{self.base}", cwd=wt)
        since = meet.stdout.strip() if meet.returncode == 0 else start
        edited = edited_tests(wt, since, "HEAD", protected)
        files = [f for f in edited if changes_lines_at(wt, since, since, f)]
        if files and files != self.tickets.data.get(str(n), {}).get("changedTests"):
            self.say.note(f"#{n} changed existing tests: {', '.join(files)}")
        self.tickets.note(n, changedTests=files)
        note = wt / handoff("changed-tests")
        if files:
            note.write_text(
                "# Existing tests this ticket changed\n\n"
                "These tests existed before this ticket, and it removed or changed some of "
                "their lines: the test writer or the builder did; the script checked that the test "
                "writer's own lines are intact. Check that each change is what the ticket asks "
                "for; a check made weaker than the ticket says is a finding.\n\n"
                + "".join(f"- {f}\n" for f in files)
            )
        elif note.exists():
            note.unlink()
        return files

    def night_review(self, wt, merged):
        """The handoff files the night review reads in its worktree `wt`: the `merged`
        tickets, the failures before tonight and the first spec."""
        (wt / ".night-flow").mkdir(exist_ok=True)
        tickets = [
            self.github.json("issue", "view", k, "--json", TICKET_FIELDS)
            for k in sorted(merged, key=int)
        ]
        (wt / handoff("tickets")).write_text("\n".join(ticket_markdown(t) for t in tickets))
        self.give_baseline(wt)
        # on purpose only the first spec (the lowest number): one spec.md, as a ticket has;
        # a night that spans specs is rare, and the review reads every ticket anyway
        for spec in sorted({parent_number(t) for t in tickets} - {None})[:1]:
            self.write_spec(wt, spec)  # one this repo doesn't have: the review goes on without


def cut_body(text):
    """`text` for a PR body: cut at MAX_BODY characters, saying so."""
    if len(text) > MAX_BODY:
        return text[:MAX_BODY] + f"\n\n(cut at {MAX_BODY} characters)"
    return text
