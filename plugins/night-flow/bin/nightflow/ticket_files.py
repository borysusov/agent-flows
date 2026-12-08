"""The handoff files of a worktree: what the script writes there for its agents, and reads back for a PR."""

import shutil

from .core import IMAGES, MAX_BODY, SPEC_FIELDS, TICKET_FIELDS, handoff
from .issues import (
    body_hash,
    is_notes,
    parent_number,
    ticket_body,
    ticket_markdown,
    tonight_markdown,
    trusted,
)
from .kinds import Reason
from .preflight import ALREADY_FAILING
from .process import run
from .protected_lines import TEST_PATH
from .worktrees import exclude_night_folder, open_worktree


class TicketFiles:
    """The handoff files of a worktree: what the script writes there for its agents (the ticket,
    its spec, tonight's queue, the failures before tonight, the night's merged tickets), and
    what it reads back for a PR (its body, its images, the existing tests it changed)."""

    def __init__(self, night):
        self.night = night  # its folder, its snapshot, its records and its GitHub

    def write_ticket(self, n, wt):
        """Write the ticket for the agent into the worktree. Return a reason to stop if the
        issue text changed after tonight's snapshot (it was reviewed before, not after)."""
        issue = self.night.github.json("issue", "view", str(n), "--json", TICKET_FIELDS)
        was = self.night.snap.get("bodies", {}).get(str(n))
        if was and was != body_hash(issue["body"]):
            return Reason(
                "edited", "the issue text changed after the night started; review it again"
            )
        (wt / handoff("ticket")).parent.mkdir(exist_ok=True)
        (wt / handoff("ticket")).write_text(ticket_markdown(issue))
        self.write_spec(wt, parent_number(issue))
        (wt / handoff("tonight")).write_text(tonight_markdown(self.night.snap, n))
        self.give_baseline(wt)
        return None

    def give_baseline(self, wt):
        """The default branch's failures before tonight, if any, into the worktree `wt`."""
        found = self.night.state / ALREADY_FAILING
        if found.is_file():
            (wt / handoff("already-failing")).parent.mkdir(exist_ok=True)
            (wt / handoff("already-failing")).write_text(found.read_text())

    def write_spec(self, wt, spec):
        """The spec the ticket belongs to, with trusted comments, as .night-flow/spec.md, and prep's
        shared decisions (its latest trusted comment starting with NOTES_MARKER) as .night-flow/notes.md."""
        if not spec:
            return
        issue = self.night.github.json("issue", "view", str(spec), "--json", SPEC_FIELDS)
        (wt / handoff("spec")).write_text(ticket_markdown(issue))
        notes = [c["body"] for c in trusted(issue) if is_notes(c)]
        if notes:
            (wt / handoff("notes")).write_text(notes[-1].strip() + "\n")

    def pr_body(self, n, wt, summary, changed=(), partial=""):
        """The PR body from the agent's pr.md, or without one from its done summary, listing
        its images, which stay in the night folder. `changed`: existing tests it changed;
        `partial`: why the ticket is only partly done, if it is."""
        pr = wt / handoff("pr")
        images = self.keep_images(n, wt)
        text = pr.read_text() if pr.is_file() else summary
        if len(text) > MAX_BODY:
            text = text[:MAX_BODY] + f"\n\n(cut at {MAX_BODY} characters)"
        return ticket_body(n, self.night.base, text, images, changed, bool(partial))

    def keep_images(self, n, wt):
        """Copy the agent's evidence files to the night folder (IMAGES/<n>/), where the report
        page links them; return their names. Nothing is pushed: night-flow pushes only night/*
        and ticket/* branches."""
        folder = wt / handoff("evidence")
        files = (
            [f for f in sorted(folder.iterdir()) if f.is_file() and not f.is_symlink()]
            if folder.is_dir()
            else []
        )
        if files:
            kept = self.night.state / IMAGES / str(n)
            kept.mkdir(parents=True, exist_ok=True)
            for f in files:
                shutil.copyfile(f, kept / f.name)
        return [f.name for f in files]

    def changed_tests(self, n, wt, since, protected, start=None):
        """Existing tests this ticket changed: those the test writer extended (`start..since`,
        #253) and those the builder changed since `since` (none of the test writer's lines:
        broken() checked). Recorded for the report, written for the ticket review, and
        returned for the PR body. A test file is one the test writer wrote in, or one whose
        path says so."""

        def changed(a, b):
            rows = run("git", "diff", "--name-status", "--no-renames", f"{a}..{b}", cwd=wt)
            return [
                name
                for status, _, name in (r.partition("\t") for r in rows.splitlines())
                if status in ("M", "D") and (name in protected or TEST_PATH.search(name))
            ]

        extended = changed(start, since) if start and start != since else []
        files = extended + [f for f in changed(since, "HEAD") if f not in extended]
        if files and files != self.night.results.get(str(n), {}).get("changedTests"):
            self.night.note(f"#{n} changed existing tests: {', '.join(files)}")
        self.night.record(n, changedTests=files)
        note = wt / handoff("changed-tests")
        if files:
            note.write_text(
                "# Existing tests this ticket changed\n\n"
                "These tests existed before this ticket. The test writer may have extended "
                "them, and the builder may have changed them; the script checked that the test "
                "writer's own lines are intact. Check that each change is what the ticket asks "
                "for; a check made weaker than the ticket says is a finding.\n\n"
                + "".join(f"- {f}\n" for f in files)
            )
        elif note.exists():
            note.unlink()
        return files

    def night_worktree(self, merged):
        """The night review's worktree, the night branch detached, with the handoff files it
        reads: the `merged` tickets, the failures before tonight and the first spec. Return it."""
        run("git", "fetch", "origin", "--tags", self.night.base)
        exclude_night_folder()  # `review` on a clone where `start` never ran
        wt = self.night.state / "wt" / "review"
        open_worktree(wt, self.night.state / "wt", "--detach", f"origin/{self.night.base}")
        (wt / ".night-flow").mkdir(exist_ok=True)
        tickets = [
            self.night.github.json("issue", "view", k, "--json", TICKET_FIELDS)
            for k in sorted(merged, key=int)
        ]
        (wt / handoff("tickets")).write_text("\n".join(ticket_markdown(t) for t in tickets))
        self.give_baseline(wt)
        # on purpose only the first spec (the lowest number): one spec.md, as a ticket has;
        # a night that spans specs is rare, and the review reads every ticket anyway
        for spec in sorted({parent_number(t) for t in tickets} - {None})[:1]:
            self.write_spec(wt, spec)
        return wt
