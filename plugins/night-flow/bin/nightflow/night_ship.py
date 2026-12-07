"""Taking a ticket's branch to merged or to a stop: rebase, push, the CI wait, fixes, gates, and a person's changes."""

from .core import (
    HANDOFF,
    MERGE_TRIES,
    METHOD_REFUSED,
    MOVED,
    NO_TESTS_STOP,
    POLL,
    STALL_LIMIT,
    UNMERGEABLE,
    Stopped,
    clip,
    clock,
    handoff,
    names,
    pause,
    ran_over,
    run,
    run_command,
    run_ids,
    try_run,
    who,
)
from .issues import body_hash
from .kinds import Reason
from .report import seen_review
from .settings import local_tests
from .shipping import (
    FixBudget,
    MergeMethods,
    foreign,
    merge_result,
    timed_out,
    wait_start,
    wait_step,
)
from .workspace import broken, close_worktree


class ShipMixin:
    """Taking a ticket's branch to merged or to a stop: rebase, push, the CI wait, fixes, gates, and a person's changes."""

    def ship(self, n, wt, branch, title, body, tests, on_pr):
        """Rebase, push, open a PR into the night branch, and wait for its checks; wait() merges
        it once they pass. Up to maxFixTries CI fix runs while red, a rebase on conflict; a PR
        that gets no check at all merges once the gates pass here. Return (pr, None) once
        merged, else (pr, reason)."""
        pr, settle, budget = None, False, self.budget(wt)
        own = []  # every head commit night-flow pushed to the branch: any other is a person's
        conflict = False  # the PR conflicted on the last look
        while True:
            tried = budget.used["rebase"]
            reason = self.rebase(n, wt, branch, tests)
            if reason:
                return pr, reason
            if conflict and budget.used["rebase"] == tried:
                # a conflict the local rebase cleared without the agent still takes a rebase
                # try (the agent's run took it otherwise), so a conflict GitHub is slow to clear
                # can't loop (#178)
                why = budget.take("rebase", agent=False)
                if why:
                    return pr, Reason("rebase", f"{pr} still conflicts with {self.base} {why}")
            conflict = False
            reason = self.foreign_push(branch, pr, own)
            if reason:
                return pr, reason
            self.view.step("pushing" if pr else "pushing and opening its PR")
            run("git", "push", "--force-with-lease", "origin", f"HEAD:refs/heads/{branch}", cwd=wt)
            pushed = run("git", "rev-parse", "HEAD", cwd=wt)
            if pushed:
                own.append(pushed)
            if pr is None:
                pr = self.github.gh(
                    "pr",
                    "create",
                    "--base",
                    self.base,
                    "--head",
                    branch,
                    "--title",
                    title,
                    "--body",
                    self.signed(body),
                    retry=False,
                )
                on_pr(pr)
                self.log(f"{who(n)} PR {pr}")
            with self.parked_while(n):  # the machine is free for another ticket meanwhile
                result, detail = self.wait(pr, n, settle, own or None)
            settle = False
            if result == "no-ci":
                result, detail = self.without_ci(n, wt, pr, detail, tests)
                if result == "fixed":
                    continue  # a gate fix: push it, and its PR waits again
            if result == "merged":
                close_worktree(wt, self.state / "wt")
                try_run("git", "branch", "-D", branch)
                return pr, None
            if result == "red":
                why = budget.take("ci")
                if why:
                    return pr, Reason("ci", f"CI still red {why} ({names(detail)}): {pr}")
                reason = self.fix_ci(n, wt, detail, tests, budget.attempt("ci"))
                if reason:
                    return pr, reason
                continue  # push the fix and wait again
            if result == "stop":
                return pr, detail
            # each rebase for a conflict is one rebase try (taken above or by the agent), and
            # the next look waits a poll
            settle = conflict = True
            self.note(f"#{n} PR conflicts with {self.base}, rebasing", kind="rebase")

    def issue_changed(self, n, pr):
        """Before a ticket's PR merges: a stop if its issue text changed after the night's
        snapshot (the ticket was built from the old text), else None (#146)."""
        was = (getattr(self, "snap", None) or {}).get("bodies", {}).get(str(n))
        if not isinstance(n, int) or not was:
            return None
        body = self.github.json("issue", "view", str(n), "--json", "body")["body"]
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
        if not hasattr(self, "budgets"):
            self.budgets = {}
        if wt not in self.budgets:
            self.budgets[wt] = FixBudget(self.cfg["maxFixTries"], 2 * self.cfg["maxFixTries"])
        return self.budgets[wt]

    def local_tests(self, wt):
        """What runs here on a PR with no CI, in the worktree `wt`: see local_tests()."""
        return local_tests(self.cfg, wt)

    def without_ci(self, n, wt, pr, sha, tests):
        """No check ran on the PR's head commit `sha`: the gates, or the repo's own test command,
        run here instead, with fix tries, then the script merges it. With nothing to run it
        never merges: untested code never reaches the night branch (#107). Return ("merged",
        None), ("fixed", None) when a fix left a commit to push, ("conflict", None) when GitHub
        calls the PR not mergeable (#196), or ("stop", reason)."""
        cmds, source = self.local_tests(wt)
        if isinstance(n, int):
            self.record(n, noCi={"ran": cmds, "from": source})
        if not cmds:
            self.note(
                f"{who(n)} no CI checks ran on {pr}, and no test command to run here",
                warn=True,
                kind="no-ci",
            )
            return "stop", Reason("no-ci", f"{NO_TESTS_STOP}; set `gates` to a test command ({pr})")
        self.note(
            f"{who(n)} no CI checks ran on {pr}: running {', '.join(cmds)} here instead",
            warn=True,
            kind="no-ci",
        )
        if run("git", "rev-parse", "HEAD", cwd=wt) != sha:
            return "stop", foreign(pr, sha)
        reason = self.gates_fixed(n, wt, tests, cmds)
        if reason:
            return "stop", reason
        if run("git", "rev-parse", "HEAD", cwd=wt) != sha:
            return "fixed", None
        edited = self.issue_changed(n, pr)
        if edited:
            return "stop", edited
        # the same merge tries and stall window as a PR with CI
        start, tries = clock(), 0
        while True:
            error = self.merge(pr, sha)
            if not error:
                return "merged", None
            tries += 1
            self.merge_refused(pr, error)
            if UNMERGEABLE.search(error):
                return "conflict", None
            if not MOVED.search(error) or tries >= MERGE_TRIES or clock() - start >= STALL_LIMIT:
                return "stop", Reason(
                    "unmerged", f"{pr} not merged: GitHub refused the merge: {error}"
                )
            pause(POLL)

    def merge_refused(self, pr, error):
        """Log GitHub's refusal. One that calls the PR not mergeable is a conflict, which the
        rebase that follows logs and handles: no gap of its own (#227)."""
        kind = None if UNMERGEABLE.search(error) else "unmerged"
        self.note(f"{pr} merge refused: {error}", warn=True, kind=kind)

    def merge(self, pr, sha):
        """Merge the PR, only if its head is still `sha`, by the first method the repo allows
        (rebase, then squash, then a merge commit). Return None, or GitHub's reason it refused."""
        if not isinstance(self.methods, MergeMethods):
            self.methods = MergeMethods(self.methods)
        method = self.methods[0]
        while True:
            try:
                self.github.gh(
                    "pr", "merge", pr, f"--{method}", "--match-head-commit", sha, retry=False
                )
                return None
            except RuntimeError as e:
                error = str(e).split(" failed: ", 1)[-1]
            now_ = self.methods.refused(method) if METHOD_REFUSED.search(error) else None
            if now_ is None:
                return clip(error)
            if now_ != method:
                self.log(f"GitHub refused {method} merging here: night PRs merge with {now_}")
            method = now_

    def gates(self, wt, cmds=None):
        """Run the config's gate commands (or `cmds`); return (gate, output) of the first
        failure, or None; output None when it ran over COMMAND_LIMIT and was stopped (#223)."""
        for gate in self.cfg["gates"] if cmds is None else cmds:
            self.view.step(f"running gate `{gate}`")
            code, output = run_command(gate, wt, self.env(wt), stopping=self.halted)
            if code != 0:
                return gate, None if code is None else output
        return None

    def gates_fixed(self, n, wt, tests, cmds=None):
        """Run the gates (or `cmds`, the test command of a PR with no CI); while one fails,
        fix-agent runs, up to maxFixTries in all for this branch (the gates run again after
        each CI fix, from the same budget). Return a reason to stop the ticket, or None once
        every gate passes."""
        budget = self.budget(wt)
        while True:
            failed = self.gates(wt, cmds)
            if not failed:
                return None
            gate, output = failed
            if output is None:  # no fix try: it would run over again, and hold the night
                return Reason("gate", f"gate `{gate}` {ran_over()}")
            why = budget.take("gate")
            if why:
                return Reason("gate", f"gate `{gate}` failed {why}: {output[-800:]}")
            attempt = budget.attempt("gate")
            (wt / handoff("gate-log")).write_text(output[-20000:])
            self.note(f"#{n} gate `{gate}` failed, fix try {attempt}", kind="gate")
            reason = self.fix(
                n,
                wt,
                f"The gate `{gate}`, a check this repo's owner runs before every push, failed on "
                f"this branch. Its output is in {handoff('gate-log')}.",
                tests,
                f"gate `{gate}` failed",
                "gate",
                attempt=attempt,
            )
            if reason:
                return reason

    def fix_ci(self, n, wt, failed, tests, attempt):
        """CI is red after a re-run: one fix-agent run on this branch, then the gates.
        Return a reason to stop the ticket, or None when there is a fix commit to push."""
        log = "\n".join(
            self.github.quiet("run", "view", run_id, "--log-failed")[-20000:]
            for run_id in run_ids(failed)
        )
        (wt / handoff("ci-log")).write_text(log)
        self.note(f"#{n} CI red ({names(failed)}), fix try {attempt}", kind="ci")
        problem = (
            f"Required CI checks ({names(failed)}) failed on this branch, also after a re-run. "
            f"The failing logs are in {handoff('ci-log')}."
        )
        return self.fix(
            n, wt, problem, tests, f"CI red ({names(failed)})", "ci", attempt=attempt
        ) or self.gates_fixed(n, wt, tests)

    def fix(self, n, wt, problem, tests, what, kind, may_skip=False, attempt=""):
        """One fix-agent run for `problem` on this branch. Return a reason to stop the ticket
        (the agent is blocked, made no commit unless `may_skip`, or changed an acceptance
        test: "tests-changed", else of the problem's `kind`), or None. The board shows the run
        as "fix <attempt>: <what>"."""
        self.view.thread.trying = f"{attempt}: {what}" if attempt else what
        keep = (
            f"Never change the test writer's lines listed in {handoff('protected-tests')} "
            f"(in {', '.join(tests)}); never"
            if tests
            else "Never"
        )
        return self.role(
            "fix",
            n,
            wt,
            f"{problem} What this branch is for is in .night-flow/ (the ticket in "
            f"{HANDOFF['ticket']}, or the night review's findings in {HANDOFF['findings']}; the "
            f"spec in {HANDOFF['spec']} and tonight's shared decisions in {HANDOFF['notes']}, if "
            f"there are any). Find the cause and fix it on this branch: "
            f"run the full test suite, then commit. {keep} skip or weaken any test. Do not push. "
            f"If the cause is outside this branch's work (another ticket's code, the CI setup, a "
            f"flaky service) or needs its own ticket, change nothing and return status blocked "
            f"with the cause.{seen_review(wt)}",
            tests=tests,
            what=what,
            kind=kind,
            may_skip=may_skip,
        ).problem

    def broken(self, wt, since, protected):
        """The test guard (see broken() outside the class): one seam tests replace."""
        return broken(wt, since, protected)

    def rebase(self, n, wt, branch, tests):
        """Rebase onto the night branch. On a conflict, rebase-agent runs from the ticket's fix
        budget (maxFixTries rebase tries, twice maxFixTries in all), each checked like a fix agent:
        a changed line of the test writer's stops at once. Return a reason to stop the ticket,
        or None once the branch sits on the night branch."""
        self.view.step(f"rebasing onto {self.base}")
        run("git", "fetch", "origin", self.base)
        onto = f"origin/{self.base}"
        if try_run("git", "rebase", onto, cwd=wt).returncode == 0:
            return None
        try_run("git", "rebase", "--abort", cwd=wt)
        budget = self.budget(wt)
        while True:
            why = budget.take("rebase")
            if why:
                return Reason("rebase", f"could not rebase {branch} onto {self.base} {why}")
            attempt = budget.attempt("rebase")
            self.note(f"#{n} rebase conflict, rebase agent try {attempt}", kind="rebase")
            self.view.thread.trying = f"{attempt}: conflict with {self.base}"
            _, problem = self.role(
                "rebase",
                n,
                wt,
                f"Rebase this branch ({branch}) onto {onto}: run `git rebase {onto}`, resolve every "
                f"conflict keeping the intent of both sides (tonight's shared decisions are in "
                f"{handoff('notes')}, if there is one), run the full test suite, and finish the "
                f"rebase. Do not push. If you cannot resolve it cleanly, run `git rebase --abort` "
                f"and return status blocked with why.{seen_review(wt)}",
                tests=tests,
                what="rebase conflict",
                kind="rebase",
            )
            if problem:
                return problem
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
        required = self.cfg["requiredChecks"] or []
        # names set in the per-repo file narrow the list; from GitHub's rules they only add to it
        only = required if self.sources.get("requiredChecks") == "per-repo" else None
        state = wait_start(clock())
        shown = []
        if settle:
            pause(POLL)
        while True:
            if self.stopping:  # Ctrl+C or a crash: this ticket is already marked stopped
                raise Stopped
            if clock() >= state["deadline"]:  # no look once the wait is over
                return timed_out(pr)[1:]
            asked = clock()
            v = self.github.json(
                "pr", "view", pr, "--json", "state,mergeStateStatus,headRefOid,statusCheckRollup"
            )
            took = clock() - asked
            state, action = wait_step(
                state, v, clock(), took, pr, required, only, self.no_ci_wait, own
            )
            if state["outside"] != shown:  # outside checks: on the board and in the report
                shown = state["outside"]
                if isinstance(n, int):
                    self.record(n, outsideChecks=[f"{c} ({b})" for c, b in shown])
            if action[0] == "done":
                return action[1], action[2]
            if action[0] == "rerun":
                for run_id in run_ids(action[1]):
                    self.github.gh("run", "rerun", run_id, "--failed")
                self.note(f"{pr} CI red ({names(action[1])}), re-running once", kind="ci")
            elif action[0] == "merge":
                edited = self.issue_changed(n, pr)
                if edited:
                    return "stop", edited
                refused = self.merge(pr, action[1])
                if refused:
                    self.merge_refused(pr, refused)
                state, action = merge_result(state, refused, pr)
                if action[0] == "done":
                    return action[1], action[2]
            outside = ", ".join(f"{c} {b}" for c, b in shown)
            self.view.step(state["step"] + (f" (not gating: {outside})" if outside else ""))
            pause(POLL)
