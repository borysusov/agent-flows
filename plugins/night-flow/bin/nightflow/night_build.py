"""Building one ticket: its worktree, the test writer, the implementer, the ticket review, and its PR body."""

import json
import re
from urllib.parse import quote

from .core import (
    ASSETS_LOCK,
    CHANGED_TESTS,
    MAX_BODY,
    NO_TEST_WRITER,
    NO_TESTS,
    PR_FILE,
    PROTECTED,
    REVIEW_FINDINGS,
    REVIEW_SCHEMA,
    SPEC_FIELDS,
    TESTS_SCHEMA,
    TICKET_DIFF,
    TICKET_FIELDS,
    TICKET_FILE,
    TicketStop,
    clock,
    cut,
    handoff,
    run,
    try_run,
    write_json,
)
from .issues import (
    all_by_hand,
    body_hash,
    evidence,
    is_notes,
    link_evidence,
    parent_number,
    ticket_body,
    ticket_markdown,
    tonight_markdown,
    trusted,
)
from .kinds import Reason
from .preflight import (
    ALREADY_FAILING,
    BASELINE_LIMIT,
    already_failing_md,
    baseline_stop_text,
    timed_run,
)
from .report import findings_md, numbered
from .settings import setup_text, ticket_cfg, ticket_setup, unknown_labels
from .tickets import BY_YOU
from .view import TAGS
from .workspace import (
    TEST_PATH,
    added_lines,
    calm_text,
    close_worktree,
    copy_files,
    head,
    open_worktree,
    protected_md,
    repo_top,
)


class BuildMixin:
    """Building one ticket: its worktree, the test writer, the implementer, the ticket review, and its PR body."""

    def build_ticket(self, issue):
        n = issue["number"]
        slug = re.sub(r"[^a-z0-9]+", "-", issue["title"].lower()).strip("-")[:40]
        branch = f"ticket/{n}-{slug}"
        wt = self.state / "wt" / str(n)
        cfg = ticket_cfg(self.cfg, issue["labels"])
        setup = ticket_setup(cfg)
        # recorded before it's assigned: a crash in between leaves a trace a resumed night clears
        self.tickets.start(n, title=issue["title"], branch=branch, setup=setup)
        self.view.step("setting up its worktree")
        self.github.gh("issue", "edit", str(n), "--add-assignee", "@me")
        run("git", "fetch", "origin", self.base)
        open_worktree(wt, self.state / "wt", "-B", branch, f"origin/{self.base}")
        unknown = unknown_labels(self.cfg, issue["labels"])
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
        if cfg["testWriter"]:
            # 1. a test writer commits failing acceptance tests from the ticket alone (no code yet)
            start = head(wt)
            out, problem = self.role(
                "tests", n, wt, f"/night-flow:tests {n}", schema=TESTS_SCHEMA, cfg=cfg
            )
            if problem:
                return self.skip(n, problem)
            if out["status"] == NO_TESTS:
                # nothing a test can check: the builder still runs, as with tests-off, but only
                # when the ticket itself marks every criterion by hand; else it's a real blocker
                if not all_by_hand((wt / TICKET_FILE).read_text()):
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
                (wt / NO_TEST_WRITER).write_text(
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
                (wt / PROTECTED).write_text(protected_md(tests))
        else:
            # the implementer writes the acceptance tests itself, so there are none to guard
            (wt / NO_TEST_WRITER).write_text(
                "No test writer ran for this ticket: write its acceptance tests yourself first.\n"
            )
            tests = {}
        # 2. a separate implementer makes them pass, and may not touch the test writer's lines
        tests_head = head(wt)
        out, problem = self.role("build", n, wt, f"/night-flow:ticket {n}", cfg=cfg, tests=tests)
        if problem:
            return self.skip(n, problem)
        self.changed_tests(n, wt, tests_head, tests)
        reason = self.gates_fixed(n, wt, tests) or self.ticket_review(n, wt, tests)
        if reason:
            return self.skip(n, reason)
        pr, reason = self.ship(
            n,
            wt,
            branch,
            f"{issue['title']} (#{n})",
            self.pr_body(n, wt, out["message"], self.changed_tests(n, wt, tests_head, tests)),
            tests,
            lambda pr: self.record(n, pr=pr),
        )
        if reason:
            return self.skip(n, reason)
        if not self.tickets.merged(n):  # Ctrl+C stopped it first: a resumed night closes it
            self.log(f"#{n} merged into {self.base}, but it stays {BY_YOU}")
            return
        self.github.gh(
            "issue",
            "close",
            str(n),
            "--comment",
            self.signed(f"Merged into {self.base} by {pr}."),
            retry=False,
        )
        self.log(f"#{n} merged")

    def ticket_review(self, n, wt, tests):
        """A fresh review agent reads only this ticket's change. Its findings get one fix-agent
        run (none with maxFixTries 0), then the gates and a second review of those findings.
        Return a reason to stop the ticket (the findings that still stand), or None to ship."""
        if not self.cfg["ticketReview"]:
            return None
        findings = self.reviewed(n, wt)
        self.record(n, review=findings)
        if not findings:
            return None
        if self.cfg["maxFixTries"] == 0:
            return Reason(
                "review",
                f"the ticket review found (no fix tries with maxFixTries 0): {numbered(findings)}",
            )
        (wt / REVIEW_FINDINGS).write_text(findings_md(f"#{n}", findings))
        self.note(
            f"#{n} ticket review: {len(findings)} findings, one fix try; worst: "
            f"{cut(findings[0], 100)}"
        )
        reason = self.fix(
            n,
            wt,
            "A reviewer read this ticket's change and found the problems numbered in "
            f"{REVIEW_FINDINGS}. Fix each one that is right. If none is, commit "
            "nothing and say why in your message: a second review decides.",
            tests,
            "ticket review findings",
            "review",
            may_skip=True,
        ) or self.gates_fixed(n, wt, tests)
        if reason:
            return Reason(reason.kind, f"{reason}. The review found: {numbered(findings)}")
        still = self.reviewed(n, wt)
        # kept: a later fix agent (CI, gate, rebase) reads them as context for its own problem
        self.record(n, reviewAfterFix=still)
        if still:
            return Reason(
                "review",
                f"the ticket review's findings still stand after a fix try: {numbered(still)}",
            )
        return None

    def reviewed(self, n, wt):
        """One /night-flow:ticket-review run on this ticket's diff; return its findings. With
        REVIEW_FINDINGS in the worktree, it checks only whether those still stand."""
        diff = run("git", "diff", f"origin/{self.base}...HEAD", cwd=wt)
        (wt / TICKET_DIFF).write_text(diff + "\n")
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
        """Copy `copyFiles` into a new worktree and run the config's `setup` there; return why
        it failed, or None. A path not copied is a warning."""
        self.copy_files(wt)
        if not self.cfg["setup"]:
            return None
        self.view.step("running setup")
        r = try_run(self.cfg["setup"], cwd=wt, env=self.env(wt, setup=True))
        if not r.returncode:
            return None
        return Reason("setup", f"setup failed: {r.stdout[-500:]}{r.stderr[-500:]}")

    def pr_body(self, n, wt, summary, changed=()):
        """The PR body from the agent's pr.md, its images pushed to the assets branch and linked
        there; without pr.md, from its done summary. `changed`: existing tests it changed."""
        pr = wt / PR_FILE
        timing = calm_text(getattr(self, "results", {}).get(str(n), {}).get("calm"))
        if not pr.is_file():
            return ticket_body(n, self.base, summary, changed=changed, timing=timing)
        text = pr.read_text()
        if len(text) > MAX_BODY:  # cut before the links grow, so no URL is cut in half
            text = text[:MAX_BODY] + f"\n\n(cut at {MAX_BODY} characters)"
        images, left = evidence(wt)
        urls = {}
        if images:
            try:
                urls = self.publish(n, wt, images)
            except RuntimeError as e:  # the PR still opens, without its images
                self.note(f"#{n} images not published: {e}", warn=True, kind="images")
                left = [f"{f.name} (push failed)" for f in images] + left
        return ticket_body(n, self.base, link_evidence(text, urls), left, changed, timing)

    def publish(self, n, wt, images):
        """Push the images to the assets branch under <n>/: one commit on top of it, or an
        orphan commit if the branch doesn't exist yet. Return {file name: its URL}. Nothing
        else goes to that branch; the ticket's branch, index and files stay as they are."""
        branch = self.cfg["assetsBranch"]
        ref = f"refs/heads/{branch}"
        index = wt / handoff("assets-index")  # a scratch index: the worktree's is untouched
        env = {"GIT_INDEX_FILE": str(index)}
        self.view.step("pushing its images")
        with ASSETS_LOCK:
            try:
                parent = []
                if run("git", "ls-remote", "--heads", "origin", ref, cwd=wt):
                    run("git", "fetch", "origin", ref, cwd=wt)
                    tip = run(
                        "git", "rev-parse", "FETCH_HEAD", cwd=wt
                    )  # what came, not what was listed
                    parent = ["-p", tip]
                    run("git", "read-tree", tip, cwd=wt, env=env)
                for f in images:
                    blob = run("git", "hash-object", "-w", str(f), cwd=wt)
                    path = f"{n}/{f.name}"
                    run(
                        "git",
                        "update-index",
                        "--add",
                        "--cacheinfo",
                        "100644",
                        blob,
                        path,
                        cwd=wt,
                        env=env,
                    )
                tree = run("git", "write-tree", cwd=wt, env=env)
                sha = run("git", "commit-tree", tree, *parent, "-m", f"Images for #{n}", cwd=wt)
                run("git", "push", "origin", f"{sha}:{ref}", cwd=wt)
            finally:
                if index.exists():
                    index.unlink()
        self.log(f"#{n} {len(images)} images pushed to {branch}")
        return {
            f.name: f"https://github.com/{self.repo}/blob/{quote(branch)}/{n}/{quote(f.name)}?raw=true"
            for f in images
        }

    def changed_tests(self, n, wt, since, protected):
        """Existing tests the builder changed since `since` (none of the test writer's lines:
        broken() checked): recorded for the report, written for the ticket review, and
        returned for the PR body. A test file is one the test writer wrote in, or one whose
        path says so."""
        rows = run("git", "diff", "--name-status", "--no-renames", f"{since}..HEAD", cwd=wt)
        files = [
            name
            for status, _, name in (r.partition("\t") for r in rows.splitlines())
            if status in ("M", "D") and (name in protected or TEST_PATH.search(name))
        ]
        if files and files != self.results.get(str(n), {}).get("changedTests"):
            self.note(
                f"#{n} changed existing tests: {', '.join(files)} (not the test writer's lines)"
            )
        self.record(n, changedTests=files)
        note = wt / CHANGED_TESTS
        if files:
            note.write_text(
                "# Existing tests this ticket changed\n\n"
                "The builder changed these tests that existed before it ran. None of the test "
                "writer's own lines changed: the script checked. Check that each change is "
                "what the ticket asks for; a check made weaker than the ticket says is a "
                "finding.\n\n" + "".join(f"- {f}\n" for f in files)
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
        (wt / TICKET_FILE).parent.mkdir(exist_ok=True)
        (wt / TICKET_FILE).write_text(ticket_markdown(issue))
        self.write_spec(wt, parent_number(issue))
        (wt / handoff("tonight")).write_text(tonight_markdown(self.snap, n))
        self.give_baseline(wt)
        return None

    def copy_files(self, wt):
        """The `copyFiles` from the checkout into the worktree `wt`, once per night warning
        about each one it can't copy."""
        warned = self.__dict__.setdefault("copy_warned", set())
        for line in copy_files(repo_top(), wt, self.cfg["copyFiles"]):
            if line not in warned:
                warned.add(line)
                self.warn(f"WARNING: copyFiles: not copied: {line}", kind="config")

    def give_baseline(self, wt):
        """The default branch's failures before tonight, if any, into the worktree `wt`."""
        found = self.state / ALREADY_FAILING
        if found.is_file():
            (wt / handoff("already-failing")).parent.mkdir(exist_ok=True)
            (wt / handoff("already-failing")).write_text(found.read_text())

    def baseline(self):
        """Once a night, before any agent: the default branch's own setup and tests, in a
        worktree of their own, at most BASELINE_LIMIT. A failure is saved for every agent as
        not theirs; a cut-off run or a failing setup is a warning (#112)."""
        done = self.state / "baseline.json"
        if done.exists():  # an earlier start of this night ran them
            stop = json.loads(done.read_text()).get("stop")
            if stop:
                self.baseline_stop(stop)
            return
        root = self.state / "wt"
        wt = root / "baseline"
        open_worktree(wt, root, "--detach", f"origin/{self.default}")
        result = {"ran": [], "failing": None}
        try:
            cmds, _ = self.local_tests(wt)
            if cmds:
                self.log(f"running the tests on {self.default} once, before any ticket")
                result = self.baseline_run(wt, cmds)
        finally:
            close_worktree(wt, root)
        write_json(done, result)
        if result.get("stop"):
            self.baseline_stop(result["stop"])

    def baseline_stop(self, text):
        """Setup or a command that decides merges fails on the default branch: every ticket
        would run, then stop at its merge, so the night stops before any agent runs (#181)."""
        reason = Reason("setup", text)
        if reason in self.tickets.night.get("stops", []):  # a resumed night: said once
            with self.lock:
                self.stops.append(reason)
        else:
            self.stop_night(reason)

    def decides_merges(self):
        """Whether the tests run here decide merges: the `gates`, or the repo's own test
        command when it has no CI."""
        return bool(self.cfg["gates"]) or not getattr(self, "ci", True)

    def baseline_run(self, wt, cmds):
        setup = [self.cfg["setup"]] if self.cfg["setup"] else []
        end, result = clock() + BASELINE_LIMIT, {"ran": [], "failing": None}
        self.copy_files(wt)
        for cmd in setup + cmds:
            env = self.env(wt, setup=cmd in setup)
            code, output = timed_run(cmd, wt, max(1, end - clock()), env)
            result["ran"].append(cmd)
            if code is None:
                self.warn(
                    f"WARNING: the tests on {self.default} took over "
                    f"{BASELINE_LIMIT // 60} minutes and were cut off: the agents get no list "
                    "of failures already there",
                    kind="config",
                )
                return result
            if code and self.decides_merges():
                result["failing"] = cmd
                result["stop"] = baseline_stop_text(self.default, cmd, cmd in setup, output)
                return result
            if code and cmd in setup:
                self.warn(
                    f"WARNING: setup fails on {self.default} ({cmd}): its tests didn't run",
                    kind="config",
                )
                return result
            if code:
                result["failing"] = cmd
                (self.state / ALREADY_FAILING).write_text(
                    already_failing_md(self.default, cmd, output)
                )
                self.warn(
                    f"WARNING: {cmd} already fails on {self.default}: the agents are told "
                    "those failures aren't theirs",
                    kind="config",
                )
        return result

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
