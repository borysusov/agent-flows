"""Building one ticket: its worktree, the test writer, the implementer, the ticket review, and its PR body."""

import re
import shutil

from .core import (
    BUILD_SCHEMA,
    IMAGES,
    MAX_BODY,
    NO_TESTS,
    REVIEW_SCHEMA,
    SPEC_FIELDS,
    TESTS_SCHEMA,
    TICKET_FIELDS,
    handoff,
)
from .errors import TicketStop
from .issues import (
    all_by_hand,
    body_hash,
    is_notes,
    merged_comment,
    parent_number,
    ticket_body,
    ticket_markdown,
    tonight_markdown,
    trusted,
)
from .kinds import Reason
from .preflight import (
    ALREADY_FAILING,
)
from .process import ran_over, run, run_command
from .protected_lines import TEST_PATH, added_lines, protected_md
from .report import findings_md, numbered
from .settings import setup_text, ticket_cfg, ticket_setup, unknown_labels
from .stale_docs import stale_docs
from .text import cut
from .tickets import BY_YOU
from .view import TAGS
from .worktrees import copy_env_files, head, open_worktree, repo_top


class BuildMixin:
    """Building one ticket: its worktree, the test writer, the implementer, the ticket review, and its PR body."""

    def build_ticket(self, issue):  # noqa: C901, PLR0912, PLR0915
        n = issue["number"]
        slug = re.sub(r"[^a-z0-9]+", "-", issue["title"].lower()).strip("-")[:40]
        branch = f"ticket/{n}-{slug}"
        wt = self.state / "wt" / str(n)
        cfg = ticket_cfg(self.cfg, issue["labels"])
        setup = ticket_setup(cfg, issue["labels"])
        # recorded before it's assigned: a crash in between leaves a trace a resumed night clears
        self.tickets.start(n, title=issue["title"], branch=branch, setup=setup)
        self.view.step("setting up its worktree")
        self.github.gh("issue", "edit", str(n), "--add-assignee", "@me")
        run("git", "fetch", "origin", self.base)
        open_worktree(wt, self.state / "wt", "-B", branch, f"origin/{self.base}")
        unknown = unknown_labels(issue["labels"])
        if unknown:
            self.note(
                f"#{n} ignoring unknown label(s): {', '.join(unknown)}", warn=True, kind="config"
            )
        with self.view.lock:
            self.view.tags[n] = [TAGS[x] for x in issue["labels"] if x in TAGS]
        self.log(f"#{n} {setup_text(setup)}")
        changed = self.write_ticket(n, wt)
        if changed:
            return self.skip(n, changed)
        setup_error = self.run_setup(wt)
        if setup_error:
            return self.stop_night(Reason("setup", f"#{n} {setup_error}"), n)
        start = head(wt)
        if setup["tests"]:
            # 1. a test writer commits failing acceptance tests from the ticket alone (no code yet)
            out, problem = self.role(
                "tests", n, wt, f"/night-flow:tests {n}", schema=TESTS_SCHEMA, cfg=cfg
            )
            if problem:
                return self.skip(n, problem)
            if out["status"] == NO_TESTS:
                # nothing a test can check: the builder still runs, as with tests-off, but only
                # when the ticket itself marks every criterion by hand; else it's a real blocker
                if not all_by_hand((wt / handoff("ticket")).read_text()):
                    return self.skip(
                        n,
                        Reason(
                            "question",
                            "test writer says blocked: it found nothing to test, but not every "
                            f"acceptance criterion is marked by hand: {out['message']}",
                        ),
                    )
                self.note(f"#{n} no automated tests: criteria are by hand")
                self.record(n, noTests=True)
                (wt / handoff("no-test-writer")).write_text(
                    "The test writer found no criterion a test can check: every acceptance "
                    "criterion is by hand. Write no acceptance tests.\n"
                )
                tests = {}
            else:
                files = run("git", "diff", "--name-only", f"{start}..HEAD", cwd=wt).splitlines()
                # its own lines, exactly: the only ones later agents may not change (#101)
                tests = added_lines(wt, start)
                # the review fix agent may not touch them either
                self.record(n, tests=files, protected=tests)
                (wt / handoff("protected-tests")).write_text(protected_md(tests))
        else:
            # the implementer writes the acceptance tests itself, so there are none to guard
            (wt / handoff("no-test-writer")).write_text(
                "No test writer ran for this ticket: write its acceptance tests yourself first.\n"
            )
            tests = {}
        # 2. a separate implementer makes them pass, and may not touch the test writer's lines
        tests_head = head(wt)
        out, problem = self.role(
            "build", n, wt, f"/night-flow:ticket {n}", schema=BUILD_SCHEMA, cfg=cfg, tests=tests
        )
        if problem:
            return self.skip(n, problem)
        partial = (out.get("partial") or "").strip()
        if partial:
            self.record(n, partial=partial)
        self.changed_tests(n, wt, tests_head, tests, start)
        reason = self.ticket_review(n, wt, tests)
        if reason:
            return self.skip(n, reason)
        pr, reason = self.ship(
            n,
            wt,
            branch,
            f"{issue['title']} (#{n})",
            self.pr_body(
                n, wt, out["message"], self.changed_tests(n, wt, tests_head, tests, start), partial
            ),
            tests,
            lambda pr: self.record(n, pr=pr),
        )
        if reason:
            return self.skip(n, reason)
        self.close_merged(n, pr, partial)

    def close_merged(self, n, pr, partial):
        """Ticket `n`'s PR merged: record it, log it, and close its issue (a partial one's
        stays open, with why)."""
        if not self.tickets.merged(n):  # Ctrl+C stopped it first: a resumed night closes it
            self.log(f"#{n} merged into {self.base}, but it stays {BY_YOU}")
            return
        comment = self.signed(merged_comment(self.base, pr, partial))
        if partial:  # its issue stays open, with why (#251)
            self.github.gh("issue", "comment", str(n), "--body", comment, retry=False)
            self.log(f"#{n} merged; partial, so its issue stays open")
            return
        self.github.gh("issue", "close", str(n), "--comment", comment, retry=False)
        self.log(f"#{n} merged")

    def ticket_review(self, n, wt, tests):
        """A fresh review agent reads only this ticket's change. Its findings get one fix-agent
        run (none with maxFixTries 0), then a second review of those findings.
        Return a reason to stop the ticket (the findings that still stand), or None to ship."""
        findings = self.reviewed(n, wt)
        self.record(n, review=findings)
        if not findings:
            return None
        if self.cfg["maxFixTries"] == 0:
            return Reason(
                "review",
                f"the ticket review found (no fix tries with maxFixTries 0): {numbered(findings)}",
            )
        (wt / handoff("review-findings")).write_text(findings_md(f"#{n}", findings))
        self.note(
            f"#{n} ticket review: {len(findings)} findings, one fix try; worst: "
            f"{cut(findings[0], 100)}"
        )
        reason = self.fix(
            n,
            wt,
            "A reviewer read this ticket's change and found the problems numbered in "
            f"{handoff('review-findings')}. Fix each one that is right. If none is, commit "
            "nothing and say why in your message: a second review decides. If a fix changes "
            f"what the PR body in {handoff('pr')} says, update that file to match the code "
            "(it is git-ignored: don't commit it); night-flow publishes it.",
            tests,
            "ticket review findings",
            "review",
            may_skip=True,
        )
        if reason:
            return Reason(reason.kind, f"{reason}. The review found: {numbered(findings)}")
        still = self.reviewed(n, wt)
        # kept: a later fix agent (CI, rebase) reads them as context for its own problem
        self.record(n, reviewAfterFix=still)
        if still:
            return Reason(
                "review",
                f"the ticket review's findings still stand after a fix try: {numbered(still)}",
            )
        return None

    def reviewed(self, n, wt):
        """One /night-flow:ticket-review run on this ticket's diff; return its findings. With
        handoff("review-findings") in the worktree, it checks only whether those still stand."""
        diff = run("git", "diff", f"origin/{self.base}...HEAD", cwd=wt)
        (wt / handoff("diff")).write_text(diff + "\n")
        stale, found = wt / handoff("stale-docs"), stale_docs(wt, diff)
        if found:
            stale.write_text(found)
        elif stale.exists():
            stale.unlink()
        out, problem = self.role(
            "ticket-review",
            n,
            wt,
            f"/night-flow:ticket-review {n}",
            schema=REVIEW_SCHEMA,
            kind="review",
        )
        if problem:
            raise TicketStop(problem)
        return out["findings"]

    def run_setup(self, wt):
        """Copy the git-ignored .env* files into a new worktree and run the config's `setup`
        there; return why it failed, or None."""
        copy_env_files(repo_top(), wt)
        if not self.cfg["setup"]:
            return None
        self.view.step("running setup")
        setup = self.cfg["setup"]
        code, output = run_command(setup, wt, self.env(wt, setup=True), stopping=self.halted)
        if code is None:  # it may hang on this ticket only: the night goes on (#223)
            raise TicketStop(Reason("setup", f"setup `{setup}` {ran_over()}"))
        if not code:
            return None
        return Reason("setup", f"setup failed: {output[-1000:]}")

    def pr_body(self, n, wt, summary, changed=(), partial=""):
        """The PR body from the agent's pr.md, or without one from its done summary, listing
        its images, which stay in the night folder. `changed`: existing tests it changed;
        `partial`: why the ticket is only partly done, if it is."""
        pr = wt / handoff("pr")
        images = self.keep_images(n, wt)
        text = pr.read_text() if pr.is_file() else summary
        if len(text) > MAX_BODY:
            text = text[:MAX_BODY] + f"\n\n(cut at {MAX_BODY} characters)"
        return ticket_body(n, self.base, text, images, changed, bool(partial))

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
            kept = self.state / IMAGES / str(n)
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
        if files and files != self.results.get(str(n), {}).get("changedTests"):
            self.note(f"#{n} changed existing tests: {', '.join(files)}")
        self.record(n, changedTests=files)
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

    def write_ticket(self, n, wt):
        """Write the ticket for the agent into the worktree. Return a reason to stop if the
        issue text changed after tonight's snapshot (it was reviewed before, not after)."""
        issue = self.github.json("issue", "view", str(n), "--json", TICKET_FIELDS)
        was = self.snap.get("bodies", {}).get(str(n))
        if was and was != body_hash(issue["body"]):
            return Reason(
                "edited", "the issue text changed after the night started; review it again"
            )
        (wt / handoff("ticket")).parent.mkdir(exist_ok=True)
        (wt / handoff("ticket")).write_text(ticket_markdown(issue))
        self.write_spec(wt, parent_number(issue))
        (wt / handoff("tonight")).write_text(tonight_markdown(self.snap, n))
        self.give_baseline(wt)
        return None

    def give_baseline(self, wt):
        """The default branch's failures before tonight, if any, into the worktree `wt`."""
        found = self.state / ALREADY_FAILING
        if found.is_file():
            (wt / handoff("already-failing")).parent.mkdir(exist_ok=True)
            (wt / handoff("already-failing")).write_text(found.read_text())

    def write_spec(self, wt, spec):
        """The spec the ticket belongs to, with trusted comments, as .night-flow/spec.md, and prep's
        shared decisions (its latest trusted comment starting with NOTES_MARKER) as .night-flow/notes.md."""
        if not spec:
            return
        issue = self.github.json("issue", "view", str(spec), "--json", SPEC_FIELDS)
        (wt / handoff("spec")).write_text(ticket_markdown(issue))
        notes = [c["body"] for c in trusted(issue) if is_notes(c)]
        if notes:
            (wt / handoff("notes")).write_text(notes[-1].strip() + "\n")
