"""The chores that leave the repo tidy around a night: tickets undone, worktrees and labels cleared, a person's commits noted."""

import contextlib
import datetime
import json

from .core import NIGHT, OLD_STOP_LABEL, STOP_LABEL
from .issues import merged_comment
from .process import try_run
from .settings import made_by_night, night_labels
from .tickets import BY_YOU
from .worktrees import close_worktree

GITHUB_COMMITTER = "noreply@github.com"  # the committer of every merge GitHub makes


def full_subject(commit):
    """A commit's whole subject from `gh pr view --json commits`: GitHub cuts a long headline
    with "…" and starts the body with "…" and the rest of it (#247)."""
    head, body = commit["messageHeadline"], commit.get("messageBody") or ""
    if head.endswith("…") and body.startswith("…"):
        return head[:-1] + body[1:].split("\n", 1)[0]
    return head


class Cleanup:
    """The chores that leave the repo tidy around a night: tickets an earlier start left in
    flight or this night stopped undone, worktrees and labels cleared, a person's commits noted."""

    def __init__(self, night):
        self.night = night  # its records, its log and its GitHub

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
