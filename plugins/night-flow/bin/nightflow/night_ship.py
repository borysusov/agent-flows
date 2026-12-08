"""Taking a ticket's branch to merged or to a stop: rebase, push, the CI wait, fixes, and a person's changes."""

from .core import METHOD_REFUSED, POLL, UNMERGEABLE
from .errors import NetworkError, Stopped
from .issues import body_hash
from .kinds import Reason
from .process import clock, pause, run, try_run
from .shipping import (
    FixBudget,
    foreign,
    merge_result,
    timed_out,
    wait_start,
    wait_step,
)
from .steps import ci_fix, rebase
from .text import clip, names, pr_number, run_ids, who
from .worktrees import close_worktree


class Shipper:
    """Taking a ticket's branch to merged or to a stop: rebase, push, the CI wait, fixes, and a person's changes."""

    def __init__(self, night):
        self.night = night  # its records, its GitHub, its runner and its queue's machine slots
        self.budgets = {}  # worktree -> its FixBudget

    def ship(self, ticket, title, body, tests, on_pr):  # noqa: C901, PLR0912, PLR0915
        """Rebase `ticket`'s branch (a Ticket with no PR yet), push it, open a PR into the night
        branch, and wait for its checks; wait() merges it once they pass. Up to maxFixTries CI
        fix runs while red, a rebase on conflict; a PR that gets no check at all stops:
        night-flow merges only what CI checked (#262). Return (pr, None) once merged, else
        (pr, reason)."""
        n, wt, branch = ticket.number, ticket.worktree, ticket.branch
        pr, settle, budget = None, False, self.budget(wt)
        own = []  # every head commit night-flow pushed to the branch: any other is a person's
        conflict = False  # the PR conflicted on the last look
        while True:
            tried = budget.used["rebase"]
            reason = self.rebase(ticket, tests)
            if reason:
                return pr, reason
            if conflict and budget.used["rebase"] == tried:
                # a conflict the local rebase cleared without the agent still takes a rebase
                # try (the agent's run took it otherwise), so a conflict GitHub is slow to clear
                # can't loop (#178)
                why = budget.take("rebase", agent=False)
                if why:
                    return pr, Reason(
                        "rebase", f"{pr} still conflicts with {self.night.base} {why}"
                    )
            conflict = False
            reason = self.foreign_push(branch, pr, own)
            if reason:
                return pr, reason
            self.night.view.doing("pushing" if pr else "pushing and opening its PR")
            run("git", "push", "--force-with-lease", "origin", f"HEAD:refs/heads/{branch}", cwd=wt)
            pushed = run("git", "rev-parse", "HEAD", cwd=wt)
            if pushed:
                own.append(pushed)
            if pr is None:
                pr = self.night.github.gh(
                    "pr",
                    "create",
                    "--base",
                    self.night.base,
                    "--head",
                    branch,
                    "--title",
                    title,
                    "--body",
                    self.night.signed(body),
                    retry=False,
                )
                on_pr(pr)
                ticket = ticket._replace(pr=pr)
                self.night.log(f"{who(n)} PR {pr}")
            # the machine is free for another ticket meanwhile
            with self.night.queue.parked_while(n):
                result, detail = self.wait(pr, n, settle, own or None)
            settle = False
            if result in ("red", "conflict"):  # a fix or a rebase runs on the machine
                self.night.queue.take_slot(n)
            if result == "no-ci":
                minutes = self.night.no_ci_wait // 60
                self.night.note(f"{who(n)} no CI checks ran on {pr}", warn=True, kind="no-ci")
                return pr, Reason(
                    "no-ci",
                    f"no CI checks ran on {pr} within {minutes} minutes: night-flow merges only "
                    "what CI checked; check that the repo's CI runs on pull requests into night/**",
                )
            if result == "merged":
                close_worktree(wt, self.night.state / "wt")
                try_run("git", "branch", "-D", branch)
                return pr, None
            if result == "red":
                why = budget.take("ci")
                if why:
                    return pr, Reason("ci", f"CI still red {why} ({names(detail)}): {pr}")
                reason = self.fix_ci(ticket, detail, tests, budget.attempt("ci"))
                if reason:
                    return pr, reason
                continue  # push the fix and wait again
            if result == "stop":
                return pr, detail
            # each rebase for a conflict is one rebase try (taken above or by the agent), and
            # the next look waits a poll
            settle = conflict = True
            self.night.note(f"#{n} PR conflicts with {self.night.base}, rebasing", kind="rebase")

    def issue_changed(self, n, pr):
        """Before a ticket's PR merges: a stop if its issue text changed after the night's
        snapshot (the ticket was built from the old text), else None (#146)."""
        was = (self.night.snap or {}).get("bodies", {}).get(str(n))
        if not isinstance(n, int) or not was:
            return None
        body = self.night.github.json("issue", "view", str(n), "--json", "body")["body"]
        if body_hash(body) == was:
            return None
        return Reason("edited", f"{pr} not merged: the issue changed while the ticket ran")

    def foreign_push(self, branch, pr, own):
        """Before a push: a stop if the ticket's branch on GitHub has a head night-flow didn't
        push (a person's commit), else None (#146)."""
        if not pr:
            return None
        line = run("git", "ls-remote", "origin", f"refs/heads/{branch}")
        sha = line.split()[0] if line.strip() else ""
        return foreign(pr, sha) if sha and sha not in own else None

    def budget(self, wt):
        """The worktree's FixBudget: maxFixTries per problem, twice that in all."""
        if wt not in self.budgets:
            self.budgets[wt] = FixBudget(
                self.night.cfg["maxFixTries"], 2 * self.night.cfg["maxFixTries"]
            )
        return self.budgets[wt]

    def merge_refused(self, pr, error):
        """Log GitHub's refusal. One that calls the PR not mergeable is a conflict, which the
        rebase that follows logs and handles: no gap of its own (#227)."""
        kind = None if UNMERGEABLE.search(error) else "unmerged"
        self.night.note(f"{pr} merge refused: {error}", warn=True, kind=kind)

    def merge(self, pr, sha):
        """Merge the PR, only if its head is still `sha`, by the first method the repo allows
        (rebase, then squash, then a merge commit). Return None, or GitHub's reason it refused.
        A NetworkError throws: the merge may have gone through, so it is no refusal."""
        method = self.night.methods[0]
        while True:
            try:
                self.night.github.gh(
                    "pr", "merge", pr, f"--{method}", "--match-head-commit", sha, retry=False
                )
                return None
            except NetworkError:  # it may have gone through: the CI wait's next look tells
                raise
            except RuntimeError as e:
                error = str(e).split(" failed: ", 1)[-1]
            now_ = self.night.methods.refused(method) if METHOD_REFUSED.search(error) else None
            if now_ is None:
                return clip(error)
            if now_ != method:
                self.night.log(f"GitHub refused {method} merging here: night PRs merge with {now_}")
            method = now_

    def fix_ci(self, ticket, failed, tests, attempt):
        """CI is red after a re-run: one fix-agent run on `ticket`'s branch. Return a reason to
        stop the ticket, or None when there is a fix commit to push."""
        log = "\n".join(
            self.night.github.quiet("run", "view", run_id, "--log-failed")[-20000:]
            for run_id in run_ids(failed)
        )
        what = f"CI red ({names(failed)})"
        self.night.note(f"#{ticket.number} {what}, fix try {attempt}", kind="ci")
        self.night.view.thread.trying = f"{attempt}: {what}"  # the board: "fix agent running (...)"
        facts = {"checks": names(failed), "log": log}
        _, problem = self.night.runner.run_step(ci_fix, ticket, tests=tests, facts=facts)
        return Reason(problem.kind, f"{what}; {problem}") if problem else None

    def rebase(self, ticket, tests):
        """Rebase `ticket`'s branch onto the night branch. On a conflict, rebase-agent runs from
        the ticket's fix budget (maxFixTries rebase tries, twice maxFixTries in all), each checked
        like a fix agent: a changed line of the test writer's stops at once. Return a reason to
        stop the ticket, or None once the branch sits on the night branch."""
        n, wt = ticket.number, ticket.worktree
        self.night.view.doing(f"rebasing onto {self.night.base}")
        run("git", "fetch", "origin", self.night.base)
        onto = f"origin/{self.night.base}"
        if try_run("git", "rebase", onto, cwd=wt).returncode == 0:
            return None
        try_run("git", "rebase", "--abort", cwd=wt)
        budget = self.budget(wt)
        while True:
            why = budget.take("rebase")
            if why:
                return Reason(
                    "rebase", f"could not rebase {ticket.branch} onto {self.night.base} {why}"
                )
            attempt = budget.attempt("rebase")
            self.night.note(f"#{n} rebase conflict, rebase agent try {attempt}", kind="rebase")
            self.night.view.thread.trying = f"{attempt}: conflict with {self.night.base}"
            facts = {"onto": onto}
            _, problem = self.night.runner.run_step(rebase, ticket, tests=tests, facts=facts)
            if problem:
                return Reason(problem.kind, f"rebase conflict; {problem}")
            if try_run("git", "merge-base", "--is-ancestor", onto, "HEAD", cwd=wt).returncode == 0:
                return None

    def wait(self, pr, n=None, settle=False, own=None):
        """Wait for the checks on the PR's head commit, with one GitHub call per poll, and merge
        it once they pass; wait_step() decides each look, this performs it. The checks: every
        GitHub Actions check, each check a ruleset or branch protection requires, and with
        requiredChecks set in the per-repo file only those (#117). Only a head commit seen green on
        GREEN_POLLS polls in a row merges, by its SHA, so a push in between waits again.
        `settle`: a poll first (after a rebase for a conflict, GitHub may still say dirty).
        Returns (result, detail): ("merged", None), ("conflict", None), ("red", failed checks
        after one re-run), ("no-ci", head SHA) when no check showed on the head commit within
        no_ci_wait and none is required, or ("stop", reason)."""
        state = wait_start(clock())
        if settle:
            pause(POLL)
        while True:
            if self.night.stopping:  # Ctrl+C or a crash: this ticket is already marked stopped
                raise Stopped
            if clock() >= state["deadline"]:  # no look once the wait is over
                return timed_out(pr)[1:]
            try:  # a closed lid or a drop: look again, until CI_TIMEOUT (#290)
                state, action = self.look(state, pr, n, own)
            except NetworkError as e:  # the look didn't happen: its state stays as it was
                self.offline(pr, e)
                continue
            if action[0] == "done":
                return action[1], action[2]
            outside = ", ".join(f"{c} {b}" for c, b in state["outside"])
            self.night.view.doing(state["doing"] + (f" (not gating: {outside})" if outside else ""))
            pause(POLL)

    def look(self, state, pr, n, own):
        """One look of the CI wait: `gh pr view`, wait_step()'s decision, and its re-run or
        merge. Return (state, action); a NetworkError on any of its calls throws, and the caller
        keeps the state it had."""
        required = self.night.cfg["requiredChecks"] or []
        # names set in the per-repo file narrow the list; from GitHub's rules they only add to it
        only = required if self.night.sources.get("requiredChecks") == "per-repo" else None
        shown = state["outside"]
        asked = clock()
        v = self.night.github.json(
            "pr", "view", pr, "--json", "state,mergeStateStatus,headRefOid,statusCheckRollup"
        )
        took = clock() - asked
        state, action = wait_step(
            state, v, clock(), took, pr, required, only, self.night.no_ci_wait, own
        )
        if state["outside"] != shown and isinstance(n, int):  # outside checks: in the report
            self.night.record(n, outsideChecks=[f"{c} ({b})" for c, b in state["outside"]])
        if action[0] == "rerun":
            for run_id in run_ids(action[1]):
                self.night.github.gh("run", "rerun", run_id, "--failed")
            # no gap yet: a red the re-run turns green was a flaky test (#248)
            self.night.note(f"{pr} CI red ({names(action[1])}), re-running once")
        elif action[0] == "merge":
            edited = self.issue_changed(n, pr)
            if edited:
                return state, ("done", "stop", edited)
            refused = self.merge(pr, action[1])
            if refused:
                self.merge_refused(pr, refused)
            state, action = merge_result(state, refused, pr)
        return state, action

    def offline(self, pr, error):
        """A GitHub call in the CI wait still failed on the network after its tries: log it,
        show it on the board, and wait a poll before the next look (#290)."""
        self.night.log(
            f"{pr}: GitHub out of reach, waiting for CI anyway ({clip(str(error), 120)})"
        )
        self.night.view.doing(f"waiting for GitHub on PR {pr_number(pr)}")
        pause(POLL)
