"""The end of a night, or of an earlier start of it: the review and its fix, stopped tickets undone, worktrees and labels cleared."""

import contextlib
import datetime
import json

from .agent_step import Ticket
from .core import NIGHT, OLD_STOP_LABEL, STOP_LABEL, TICKET_FIELDS, handoff
from .errors import NightStop, TicketStop
from .issues import merged_comment, parent_number, ticket_markdown
from .kinds import reason_of
from .process import run, try_run
from .protected_lines import merge_protected
from .report import fix_body, proved, verified
from .settings import made_by_night, night_labels
from .shipping import GITHUB_COMMITTER
from .steps import night_fix, night_review
from .tickets import BY_YOU
from .worktrees import close_worktree, exclude_night_folder, head, open_worktree


def full_subject(commit):
    """A commit's whole subject from `gh pr view --json commits`: GitHub cuts a long headline
    with "…" and starts the body with "…" and the rest of it (#247)."""
    head, body = commit["messageHeadline"], commit.get("messageBody") or ""
    if head.endswith("…") and body.startswith("…"):
        return head[:-1] + body[1:].split("\n", 1)[0]
    return head


class NightEnd:
    """The end of a night, or of an earlier start of it: the review and its fix, stopped tickets undone, worktrees and labels cleared."""

    def __init__(self, night):
        self.night = night  # its records, its GitHub and the parts the review's fix ships with

    def retry_cut_off(self):
        """The tickets an earlier start of this night left in flight (it died, or Ctrl+C) run
        again from the start: their PR closed, branch and worktree removed, unassigned, their
        result dropped so the report counts them once. One whose PR merged meanwhile is merged."""
        for k, r in self.night.tickets.cut_off():
            n = int(k)
            if self.undo(k, r) == "MERGED":
                # a comment that may have gone through is not sent twice; a partial ticket's
                # issue stays open (#251)
                comment = self.night.signed(
                    merged_comment(self.night.base, r["pr"], r.get("partial"))
                )
                if r.get("partial"):
                    self.night.github.quiet("issue", "comment", k, "--body", comment, retry=False)
                else:
                    self.night.github.quiet("issue", "close", k, "--comment", comment, retry=False)
                self.night.tickets.merged(n, cut_off=True)
                self.night.log(f"#{n} merged while the night was cut off")
                continue
            self.night.tickets.forget(n)
            self.night.warn(f"#{n} was cut off: running it again from the start")

    def undo(self, k, r):
        """Undo a ticket's run so a night can start it afresh: its PR closed, its branch and
        worktree removed, unassigned. Return "MERGED", and undo nothing, if its PR merged."""
        pr, branch = r.get("pr"), r.get("branch")
        state = self.night.github.json("pr", "view", pr, "--json", "state")["state"] if pr else None
        if state == "MERGED":
            return state
        if state == "OPEN":
            # no --delete-branch: gh would delete the local branch too, which fails while the
            # ticket's worktree still has it checked out (#179); the branch goes below
            self.night.github.quiet("pr", "close", pr)
        if branch:
            try_run("git", "push", "origin", "--delete", branch)
        close_worktree(self.night.state / "wt" / k, self.night.state / "wt")
        if branch:
            try_run("git", "branch", "-D", branch)
        self.night.github.quiet("issue", "edit", k, "--remove-assignee", "@me")
        return state

    def own_commits(self):
        """(author time, full subject) of each commit in the night's merged PRs (every merged ticket,
        and the review's fix): a rebase merge keeps both, with the merging user as committer."""
        prs = [
            r["pr"]
            for _, r in self.night.tickets.items()
            if r.get("status") == "merged" and r.get("pr")
        ]
        with contextlib.suppress(OSError, ValueError, AttributeError):
            prs.append(json.loads((self.night.state / "fix.json").read_text())["pr"])
        own = set()
        for pr in filter(None, prs):
            try:
                commits = self.night.github.json("pr", "view", pr, "--json", "commits")["commits"]
            except (RuntimeError, KeyError, TypeError):
                continue
            for c in commits:
                when = datetime.datetime.fromisoformat(c["authoredDate"].replace("Z", "+00:00"))
                own.add((int(when.timestamp()), full_subject(c)))
        return own

    def person_commits(self):
        """The night branch's commits from a person, not a night PR's merge, for the report: on
        the first-parent line every commit GitHub made by merging has GitHub as its committer
        (#146), and a rebase-merged PR's commits keep their author time and subject (#179).
        They are allowed: later tickets rebased onto them."""
        tag = f"night-start-{self.night.date}"
        if try_run("git", "fetch", "origin", self.night.base).returncode:
            return
        r = try_run(
            "git",
            "log",
            "--first-parent",
            "--format=%h %ce %at %s",
            f"{tag}..origin/{self.night.base}",
        )
        if r.returncode:
            return
        lines = [[*line.split(" ", 3), "", "", ""][:4] for line in r.stdout.splitlines() if line]
        own = self.own_commits() if any(e != GITHUB_COMMITTER for _, e, _, _ in lines) else set()
        found = [
            f"{sha} {subject}"
            for sha, email, at, subject in lines
            if email != GITHUB_COMMITTER and (int(at or 0), subject) not in own
        ]
        if found:
            self.night.record(NIGHT, personCommits=found)
            self.night.log(
                f"the night branch got {len(found)} commit(s) from a person",
                kind="changed-by-person",
            )

    def clean_stopped(self):
        """The night is over: every ticket it stopped is undone, so the next night redoes it
        like any other ticket. One stopped by you (Ctrl+C) stays for `start --resume`."""
        for k, r in self.night.tickets.stopped_items():
            if r.get("reason") == BY_YOU or r.get("cleaned"):
                continue
            if self.undo(k, r) == "MERGED":
                self.night.log(f"#{k} stopped, but its PR merged: left as it is")
                continue
            self.night.tickets.note(int(k), cleaned=True)
            self.night.log(
                f"#{k}: unassigned, its branch and worktree removed; the next night redoes it"
            )

    def clear_labels(self):
        """The night is over: its labels leave every ticket of its queue (merged, stopped, not
        run), and each one no open issue uses any more leaves the repo. Prep adds them again for
        the next night. Not after Ctrl+C: a resumed night still needs them."""
        removed, tickets = set(), []
        snap = self.night.snap or {}  # none if the night stopped before its queue
        for n in snap.get("tickets", []):
            info = self.night.github.json("issue", "view", str(n), "--json", "labels")
            mine = night_labels([x["name"] for x in info["labels"]])
            if mine:
                self.night.github.quiet("issue", "edit", str(n), "--remove-label", ",".join(mine))
                removed.update(mine)
                tickets.append(n)
        repo = (
            self.night.github.json("label", "list", "--json", "name,description", "--limit", "1000")
            if removed
            else []
        )
        made = {x["name"] for x in repo if made_by_night(x["name"], x["description"])}
        deleted = []
        for label in sorted(removed & made):
            used = self.night.github.json(
                "issue",
                "list",
                "--state",
                "open",
                "--label",
                label,
                "--json",
                "number",
                "--limit",
                "1",
            )
            if not used:
                self.night.github.quiet("label", "delete", label, "--yes")
                deleted.append(label)
        if any(x["name"] == OLD_STOP_LABEL for x in repo):
            self.move_old_stop_label()
            deleted.append(OLD_STOP_LABEL)
        self.night.tickets.note_night(labels={"tickets": tickets, "deleted": deleted})
        if tickets:
            self.night.log(
                f"the night's labels removed from {len(tickets)} tickets; deleted {len(deleted)} from the repo"
            )

    def move_old_stop_label(self):
        """Issues an older night-flow stopped trade the stop label's old name for today's,
        and the old one leaves the repo (#228)."""
        old = self.night.github.json(
            "issue",
            "list",
            "--state",
            "all",
            "--label",
            OLD_STOP_LABEL,
            "--json",
            "number",
            "--limit",
            "1000",
        )
        for x in old or []:
            self.night.github.quiet(
                "issue",
                "edit",
                str(x["number"]),
                "--remove-label",
                OLD_STOP_LABEL,
                "--add-label",
                STOP_LABEL,
            )
        self.night.github.quiet("label", "delete", OLD_STOP_LABEL, "--yes")

    def clear_worktrees(self):
        """The night is over: remove every worktree in wt/ but a ticket's stopped by you (kept
        for `start --resume`), so the state folder holds logs and reports, not checkouts and node_modules.
        A merged ticket's branch is on GitHub; removing a worktree keeps its local branch."""
        folder = self.night.state / "wt"
        if not folder.is_dir():
            return
        for wt in sorted(folder.iterdir()):
            if self.night.results.get(wt.name, {}).get("reason") == BY_YOU:
                continue
            close_worktree(wt, folder)
        try_run("git", "worktree", "prune")
        with contextlib.suppress(OSError):
            folder.rmdir()  # only if no worktree of a ticket stopped by you is left

    def review(self):  # noqa: PLR0915
        """Review the whole night branch while the owner sleeps; the report shows it in the morning."""
        with self.night.view.owner("night"):
            self.night.runner.open_tmp("night")
            merged = self.night.tickets.numbers("merged")
            self.night.view.doing("setting up the review")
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
            self.night.builder.give_baseline(wt)
            # on purpose only the first spec (the lowest number): one spec.md, as a ticket has;
            # a night that spans specs is rare, and the review reads every ticket anyway
            for spec in sorted({parent_number(t) for t in tickets} - {None})[:1]:
                self.night.builder.write_spec(wt, spec)
            # the review runs the fast checks (lint, types, unit tests), so it needs the project's dependencies
            setup_error = self.night.builder.run_setup(wt)
            note = ""
            if setup_error:
                self.night.log(
                    f"review: {setup_error}; reviewing by reading only", kind="review-run"
                )
                (wt / handoff("setup-failed")).write_text(setup_error + "\n")
                note = f"The review read the code without running the tests: {setup_error}\n\n"
            self.night.log(f"reviewing {self.night.base} ({len(merged)} merged tickets)")
            try:
                ticket = Ticket("night", wt, None, None)  # the night branch, detached
                facts = {"date": self.night.date}
                out, problem = self.night.runner.run_step(night_review, ticket, facts=facts)
                done = problem is None
                findings, covered = proved(out) if done else ([], "")
                text = out["message"] + covered if done else f"Review stopped: {problem}"
                (self.night.state / "review.md").write_text(note + text)
                if (self.night.state / "fix.json").exists():
                    (
                        self.night.state / "fix.json"
                    ).unlink()  # a re-run's findings replace the last ones
                if findings:
                    self.fix_review(wt, findings, setup_error)
            except (TicketStop, NightStop) as e:  # the cap, or a usage limit that resets too late
                if isinstance(e, NightStop):
                    self.night.stop_night(reason_of(e))
                (self.night.state / "review.md").write_text(f"{note}Review stopped: {e}")
                self.night.log(f"review stopped: {e}", kind="review-run")
            except RuntimeError as e:  # a failed review must not lose the night's report
                self.night.log(f"review failed: {e}", kind="review-run")
            finally:
                close_worktree(wt, self.night.state / "wt")
                self.night.runner.close_tmp("night")

    def fix_review(self, wt, findings, setup_error=None):
        """One agent fixes what it safely can of the review's findings, on a branch from the night
        branch that ships like a ticket. fix.json says which findings were fixed and which are left.
        The review already ran `setup` in `wt`; if it failed (`setup_error`), the fix stops
        before it starts."""
        fix = {"findings": findings, "status": "running", "left": {}}

        def save(**fields):
            fix.update(fields)
            (self.night.state / "fix.json").write_text(json.dumps(fix, indent=2))

        save()
        try:
            reason = setup_error or self.fix_findings(wt, findings, save)
        except TicketStop as e:  # e.g. the fix agent hit maxBudgetUsd: only the fix stops
            reason = str(e)
        except NightStop as e:
            self.night.stop_night(reason_of(e))
            reason = str(e)
        except Exception as e:  # a failed fix must not lose the night's report
            reason = f"error: {e}"
        if reason:
            save(status="stopped", reason=reason)
            self.night.log(f"REVIEW FIX STOPPED: {reason}")
        else:
            save(status="merged")
            self.night.log("review fix merged")

    def fix_findings(self, wt, findings, save):
        """Return a reason the fix stopped, or None once its PR merged."""
        branch = f"review-fix/{self.night.date}-{datetime.datetime.now():%H%M%S}"
        # the night review's tidy already undid what its test run rewrote
        run("git", "switch", "-C", branch, cwd=wt)
        tests = merge_protected(*(v.get("protected") for k, v in self.night.tickets.items()))
        before = head(wt)
        self.night.log(f"fixing {len(findings)} review findings on {branch}")
        facts = {
            "date": self.night.date,
            "base": self.night.base,
            "findings": findings,
            "tests": tests,
        }
        ticket = Ticket("night", wt, branch, None)
        out, problem = self.night.runner.run_step(night_fix, ticket, tests=tests, facts=facts)
        if out.get("status") == "done":
            save(left={str(x["finding"]): x["why"] for x in out["left"]})
        if problem:
            return str(problem)
        # "fixed" only where the script sees a change for the finding (#136)
        changed = run("git", "diff", "--name-only", f"{before}..HEAD", cwd=wt).splitlines()
        checked = verified(findings, out, changed)
        save(verified=checked)
        _, reason = self.night.shipper.ship(
            "night",
            wt,
            branch,
            f"Fixes from the review of {self.night.base}",
            fix_body(self.night.base, findings, out, checked),
            tests,
            lambda pr: save(pr=pr),
        )
        return reason
