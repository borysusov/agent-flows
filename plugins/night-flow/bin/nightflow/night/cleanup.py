"""The chores that leave the repo tidy around a night: tickets undone, worktrees and labels
cleared, a person's commits noted."""

import contextlib
import datetime
import re

from .. import process
from ..core import OLD_STOP_LABEL, STOP_LABEL, night_start_tag
from ..folder.kept_work import KeptWork
from ..folder.tickets import BY_YOU
from ..git import worktrees
from ..github.issues import merged_comment, signed
from ..github.repo_facts import ci_state
from ..kinds import StopKind
from ..settings import made_by_night, night_labels
from ..text import clip

GITHUB_COMMITTER = "noreply@github.com"  # the committer of every merge GitHub makes
# gh's word for an issue deleted or moved to another repo
ISSUE_GONE = re.compile(r"Could not resolve to an issue", re.I)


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

    def __init__(self, say, github, folder, tickets, of, ticket_branch):
        self.say, self.github, self.folder, self.tickets = say, github, folder, tickets
        self.ticket_branch = ticket_branch  # a TicketBranch: removes a branch and worktree
        self.base, self.date = of.base, of.date  # of a NightOf
        self.kept_work = KeptWork(folder.kept_work, tickets.lock)  # outlives the night (#482)

    def retry_cut_off(self):
        """The tickets an earlier start of this night left in flight (it died, or Ctrl+C) run
        again from the start: their PR closed, branch and worktree removed, unassigned, their
        result dropped so the report counts them once. One whose PR merged meanwhile is merged.
        One picked up from kept work, or cut off in its second try, keeps its work instead."""
        kept = self.kept_work.all()
        second = self.tickets.night.get("secondTry", [])
        for k, r in self.tickets.cut_off():
            n = int(k)
            # picked up from kept work (#482), or in its second try (#447): its work stays kept
            if k in kept or (k in second and self.kept_for_resume(k, r)):
                self.ticket_branch.remove(None, self.folder.worktree(k))
                self.tickets.forget(n)
                self.say.warn(f"#{n} was cut off: picking up its kept work again")
                continue
            if self.undo(k, r):
                # a comment that may have gone through is not sent twice; a partial ticket's
                # issue stays open (#251)
                comment = signed(merged_comment(self.base, r["pr"], r.get("partial")))
                if r.get("partial"):
                    self.github.try_gh(
                        "issue", "comment", k, "--body", comment, safe_to_repeat=False
                    )
                else:
                    self.github.try_gh(
                        "issue", "close", k, "--comment", comment, safe_to_repeat=False
                    )
                self.tickets.merged(n, cut_off=True)
                with self.tickets.lock:  # the follow-ups its runs resolved count now (#320)
                    self.folder.resolve_follow_ups(n)
                self.say.log(f"#{n} merged while the night was cut off")
                continue
            self.tickets.forget(n)
            with self.tickets.lock:  # what the undone run resolved goes with it (#320)
                self.folder.drop_pending(n)
            self.say.warn(f"#{n} was cut off: running it again from the start")

    def undo(self, k, r):
        """Undo a ticket's run so a night can start it afresh: its open PR closed, its branches
        (on GitHub and local) and worktree removed, unassigned. Return whether its PR had
        merged: then it stays assigned, and its branches and worktree still go, so a partial or
        reopened ticket can run again (#385)."""
        pr = r.get("pr")
        state = self.github.json("pr", "view", pr, "--json", "state")["state"] if pr else None
        if state == "OPEN":
            # no --delete-branch: gh would delete the local branch too, which fails while the
            # ticket's worktree still has it checked out (#179); the branch goes below
            self.github.try_gh("pr", "close", pr)
        self.ticket_branch.remove(r.get("branch"), self.folder.worktree(k))
        if state == "MERGED":
            return True
        self.github.try_gh("issue", "edit", k, "--remove-assignee", "@me")
        return False

    def own_commits(self):
        """(author time, full subject) of each commit in the night's merged PRs (every merged
        ticket, and the review's fix): a rebase merge keeps both, with the merging user as
        committer."""
        prs = [
            r["pr"] for _, r in self.tickets.items() if r.get("status") == "merged" and r.get("pr")
        ]
        with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
            prs.append(self.folder.read_fix().get("pr"))  # a stopped fix has none (#434)
        own = set()
        for pr in filter(None, prs):
            try:
                commits = self.github.json("pr", "view", pr, "--json", "commits")["commits"]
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
        tag = night_start_tag(self.date)
        if process.try_run("git", "fetch", "origin", self.base).returncode:
            return
        r = process.try_run(
            "git",
            "log",
            "--first-parent",
            "--format=%h %ce %at %s",
            f"{tag}..origin/{self.base}",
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
            self.tickets.note_night(personCommits=found)
            self.say.log(
                f"the night branch got {len(found)} commit(s) from a person",
                kind=StopKind.CHANGED_BY_PERSON,
            )

    def clean_stopped(self):
        """The night is over: every ticket it stopped is undone, so the next night redoes it
        like any other ticket. One stopped by you (Ctrl+C) stays for `start --resume`."""
        for k, r in self.tickets.stopped_items():
            if r.get("reason") == BY_YOU or r.get("cleaned"):
                continue
            if r.get("kind") == StopKind.GITHUB_DOWN and self.keep(k, r):
                continue
            self.kept_work.drop(k)  # a picked-up ticket's own stop: undone like any other
            try:
                merged = self.undo(k, r)
            except RuntimeError as e:  # its PR can't be read: the other tickets still go (#467)
                self.say.log(
                    f"#{k}: can't be undone now ({clip(str(e), 120)})", kind=StopKind.GITHUB
                )
                continue
            if merged:
                self.say.log(f"#{k} stopped, but its PR merged: only its branches and worktree go")
                continue
            self.tickets.note(int(k), cleaned=True)
            self.say.log(
                f"#{k}: unassigned, its branch and worktree removed; the next night redoes it"
            )

    def clear_kept(self):
        """Kept work whose issue is closed now, or gone (deleted, moved), has nothing to go
        on to: undone like an own stop, and no longer kept. An issue GitHub can't tell of
        now (down, the night stopping) keeps its work: a later night looks again."""
        for k, r in self.kept_work.all().items():
            try:
                found = self.github.json("issue", "view", k, "--json", "state") or {}
            except RuntimeError as e:
                if not ISSUE_GONE.search(str(e)):
                    self.say.log(f"#{k}: its issue can't be read now ({clip(str(e), 120)}): kept")
                    continue
                found = {"state": "GONE"}
            if found.get("state") == "OPEN":
                continue
            kept = r.get("kept") or {}
            self.undo(k, {"pr": kept.get("pr"), "branch": kept.get("branch")})
            self.kept_work.drop(k)
            what = "is closed" if found.get("state") == "CLOSED" else "is gone"
            self.say.log(f"#{k} {what}: its kept work is undone")

    def keep(self, k, r):
        """A ticket stopped as GitHub down keeps its work for the next night (#448): its open
        PR stays open and its branch on GitHub; only its worktree goes. Return whether it had
        work to keep."""
        kept = self.kept_of(r)
        if kept is None:
            return False
        url, branch, ci = kept["pr"], kept["branch"], kept["ci"]
        self.ticket_branch.remove(None, self.folder.worktree(k))
        self.github.try_gh("issue", "edit", k, "--remove-assignee", "@me")
        self.tickets.note(int(k), kept=kept, cleaned=True)
        self.kept_work.keep(k, {**self.tickets.get(int(k)), "kept": kept})  # #482
        what = f"PR {url} ({ci})" if url else f"branch {branch}"
        self.say.log(f"#{k} stopped as GitHub down: its {what} kept for the next night")
        return True

    def kept_for_resume(self, k, r):
        """Ticket `k` (its record `r`), cut off in its second try, keeps its work for the
        resumed night to pick up. Return whether it had work to keep."""
        kept = self.kept_of(r)
        if kept is not None:
            self.kept_work.keep(k, {**r, "kept": kept})
        return kept is not None

    def kept_of(self, r):
        """The work a ticket's record `r` has to keep, {branch, pr, ci, base}: its open PR or
        its branch on GitHub; None if neither is left. GitHub still not answering keeps the
        branch: nothing is lost."""
        branch = r.get("branch")
        if not branch:
            return None
        try:
            pr = self.ticket_branch.open_pr_of(branch)
            if not pr and not self.ticket_branch.pushed(branch):
                return None
            url, ci = (pr["url"], ci_state(pr["statusCheckRollup"])) if pr else (None, None)
        except RuntimeError:
            url, ci = r.get("pr"), None
        return {"branch": branch, "pr": url, "ci": ci, "base": self.sits_on(branch)}

    def sits_on(self, branch):
        """The commit of the night branch that `branch` (as pushed, else as here) sits on: the
        next night's rebase moves only the commits after it (#448). None if git can't tell."""
        for ref in (f"origin/{branch}", branch):
            r = process.try_run("git", "merge-base", ref, f"origin/{self.base}")
            if r.returncode == 0:
                return r.stdout.strip()
        return None

    def clear_labels(self, snap):
        """The night is over: its labels leave every ticket of its queue (`snap`, the queue as
        the night started: None if it stopped before its queue) merged, stopped or not run, and
        each one no open issue uses any more leaves the repo. Prep adds them again for the next
        night. Not after Ctrl+C: a resumed night still needs them. A night that stopped leaves
        the tickets it never started as prep labelled them, so a rerun picks them up (#436)."""
        removed, tickets = set(), []
        snap = snap or {}
        stopped = bool(self.tickets.night.get("stops"))
        for n in snap.get("tickets", []):
            if stopped and str(n) not in self.tickets.data:
                continue
            try:
                info = self.github.json("issue", "view", str(n), "--json", "labels")
            except RuntimeError as e:  # gone or hidden now: the others' labels still go (#467)
                self.say.log(
                    f"#{n}: its labels can't be read ({clip(str(e), 120)}): left as they are",
                    kind=StopKind.GITHUB,
                )
                continue
            mine = night_labels([x["name"] for x in info["labels"]])
            if mine:
                self.github.try_gh("issue", "edit", str(n), "--remove-label", ",".join(mine))
                removed.update(mine)
                tickets.append(n)
        repo = (
            self.github.json("label", "list", "--json", "name,description", "--limit", "1000")
            if removed
            else []
        )
        made = {x["name"] for x in repo if made_by_night(x["name"], x["description"])}
        deleted = []
        for label in sorted(removed & made):
            used = self.github.json(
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
                self.github.try_gh("label", "delete", label, "--yes")
                deleted.append(label)
        if any(x["name"] == OLD_STOP_LABEL for x in repo):
            self.move_old_stop_label()
            deleted.append(OLD_STOP_LABEL)
        self.tickets.note_night(labels={"tickets": tickets, "deleted": deleted})
        if tickets:
            self.say.log(
                f"the night's labels removed from {len(tickets)} tickets; "
                f"deleted {len(deleted)} from the repo"
            )

    def move_old_stop_label(self):
        """Issues an older night-flow stopped trade the stop label's old name for today's,
        and the old one leaves the repo (#228)."""
        old = self.github.json(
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
            self.github.try_gh(
                "issue",
                "edit",
                str(x["number"]),
                "--remove-label",
                OLD_STOP_LABEL,
                "--add-label",
                STOP_LABEL,
            )
        self.github.try_gh("label", "delete", OLD_STOP_LABEL, "--yes")

    def clear_worktrees(self):
        """The night is over: remove every worktree in wt/ but a ticket's stopped by you (kept
        for `start --resume`), so the night folder holds logs and reports, not checkouts and
        node_modules. A merged ticket's branch is on GitHub; removing a worktree keeps its local
        branch."""
        folder = self.folder.worktrees
        if not folder.is_dir():
            return
        for wt in sorted(folder.iterdir()):
            if self.tickets.data.get(wt.name, {}).get("reason") == BY_YOU:
                continue
            worktrees.close_worktree(wt, folder)
        process.try_run("git", "worktree", "prune")
        with contextlib.suppress(OSError):
            folder.rmdir()  # only if no worktree of a ticket stopped by you is left
