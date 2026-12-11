"""The agent run: one claude -p from its command line to its answer, on the fake launch; and
the real launch, with a small Python script in claude's place."""

import datetime
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fake_launch import BUDGET, CRASH, DONE_OUT, FORCED_BLOCKED, FakeLaunch, claude_out, limited
from fake_repo import commit, git, hostile_config, identity
from fakes import PLUGIN, agent_runs_night, fix_night, issue, nf

T0 = datetime.datetime(2026, 12, 7, 3, 0)
FIVE = int(datetime.datetime(2026, 12, 7, 5, 0).timestamp())


class AgentRun(unittest.TestCase):
    """#144, #183: the budget, usage-limit and retry rules of one agent run."""

    def setUp(self):
        self.n = agent_runs_night()
        self.wt = Path(tempfile.mkdtemp())
        self.clock, self.paused = [T0], []
        self.launch = None  # the FakeLaunch of the latest ask()

        def pause(seconds):
            self.paused.append(seconds)
            self.clock[0] += datetime.timedelta(seconds=seconds)

        self.signed_in = True
        for p in (
            mock.patch.object(nf.process, "now", lambda: self.clock[0]),
            mock.patch.object(nf.process, "now", lambda: self.clock[0]),  # too_late()
            mock.patch.object(nf.process, "pause", pause),
            mock.patch.object(nf.agent_run, "claude_signed_in", lambda *a: self.signed_in),
        ):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, *answers, kind="build", **kw):
        self.launch = self.n.agent_runs.launch = FakeLaunch(*answers)
        return self.n.agent_runs.ask(nf.Ticket(1, self.wt, None, None), "x", kind, **kw)

    def test_an_answer_comes_back_from_the_command_the_night_s_settings_make(self):
        out = self.ask(claude_out(DONE_OUT), schema=nf.REVIEW_SCHEMA)
        self.assertEqual(out, DONE_OUT["structured_output"])
        ((ticket, wt, prompt, kind, schema, model),) = self.launch.calls
        self.assertEqual((ticket, wt, prompt, kind), (1, self.wt, "x", "build"))
        self.assertEqual((schema, model), (nf.REVIEW_SCHEMA, nf.DEFAULTS["model"]))

    def test_each_run_logs_its_start_and_cost(self):
        # the report times and prices each run from these lines (#110)
        self.ask(claude_out({**DONE_OUT, "total_cost_usd": 0.5}), kind="build")
        self.assertEqual(self.n.lines, ["#1 build run started", "#1 build run: $0.50"])
        self.n.view.spend.assert_called_once_with(1, 0.5)

    def test_a_run_whose_cost_is_null_logs_no_cost(self):
        # #484 L5: claude -p may print "total_cost_usd": null; the night goes on
        out = self.ask(claude_out({**DONE_OUT, "total_cost_usd": None}))
        self.assertEqual(out["status"], "done")
        self.assertEqual(self.n.lines, ["#1 build run started", "#1 build run: $0.00"])

    def test_a_ticket_s_own_settings_make_its_command(self):
        self.ask(cfg={**nf.DEFAULTS, "model": nf.SONNET})
        self.assertEqual(self.launch.calls[0].model, nf.SONNET)

    def test_its_run_file_keeps_the_answer_with_the_run_s_wall_time(self):
        # the agent says 8 ms; the launch measured 300 (#256)
        self.ask(nf.Ran(json.dumps({**DONE_OUT, "duration_ms": 8}), "", 0, 300))
        [f] = self.n.folder.runs.glob("1-build-*.json")
        data = json.loads(f.read_text())
        self.assertEqual((data["duration_ms"], data["wall_ms"]), (8, 300))
        self.assertEqual(data["structured_output"], DONE_OUT["structured_output"])

    def test_a_run_file_that_is_not_json_is_kept_as_it_is(self):
        with self.assertRaises(nf.TicketStop):
            self.ask(nf.Ran("", "boom", 1))
        [f] = self.n.folder.runs.glob("1-build-*.json")
        self.assertEqual(f.read_text(), "boom")

    def test_the_board_names_the_try_on_its_first_run_only(self):
        self.ask(CRASH, claude_out(DONE_OUT), kind="fix", trying="1: CI red (lint)")
        doing = [c.args[0] for c in self.n.view.doing.call_args_list if "running" in c.args[0]]
        self.assertEqual(doing, ["fix agent running (1: CI red (lint))", "fix agent running"])

    def test_a_budget_hit_stops_only_the_ticket(self):
        with self.assertRaises(nf.TicketStop) as e:
            self.ask(claude_out(BUDGET), kind="fix")
        self.assertEqual(str(e.exception), "fix agent run hit maxBudgetUsd ($5)")
        self.assertEqual(nf.reason_of(e.exception).kind, "budget")

    def test_a_usage_limit_waits_then_runs_again(self):
        self.assertEqual(
            self.ask(claude_out(limited(FIVE)), claude_out(DONE_OUT))["status"], "done"
        )
        self.assertEqual(len(self.launch.calls), 2)
        self.assertEqual(self.n.agent_runs.paused_until, datetime.datetime.fromtimestamp(FIVE))
        self.assertGreaterEqual(self.clock[0], datetime.datetime.fromtimestamp(FIVE))

    def test_a_usage_limit_that_never_lifts_stops_the_night(self):
        with self.assertRaises(nf.NightStop) as e:
            self.ask(claude_out(limited(FIVE)))
        self.assertEqual(
            str(e.exception),
            f"usage limit: #1 code agent still refused after {nf.USAGE_WAITS} waits",
        )

    def test_a_failed_run_is_retried_once_after_a_pause(self):
        # #183: a network blip after the laptop wakes ends nothing
        for failed in (CRASH, claude_out({"is_error": True, "result": "API Error: 529"})):
            self.paused.clear()
            self.assertEqual(self.ask(failed, claude_out(DONE_OUT))["status"], "done")
            self.assertEqual(self.paused, [nf.AGENT_RETRY])

    def test_a_second_failure_stops_only_its_ticket(self):
        with self.assertRaises(nf.TicketStop) as e:
            self.ask(CRASH, claude_out({"is_error": True, "result": "API Error: 500"}))
        reason = nf.reason_of(e.exception)
        self.assertEqual(reason.kind, "agent-error")
        self.assertIn("code agent run failed twice", reason)
        self.assertIn("API Error: 500", reason)

    def test_a_forced_blocked_answer_runs_the_agent_once_more(self):
        # #417: blocked only because claude -p forced its answer is night-flow's own failure
        out = self.ask(claude_out(FORCED_BLOCKED), claude_out(DONE_OUT))
        self.assertEqual(out["status"], "done")
        self.assertEqual(len(self.launch.calls), 2)
        self.assertIn(
            "#1 code agent run's answer was forced while a background command ran", self.n.lines[2]
        )

    def test_a_second_forced_blocked_answer_is_the_answer(self):
        out = self.ask(claude_out(FORCED_BLOCKED))
        self.assertEqual(out["status"], "blocked")
        self.assertEqual(len(self.launch.calls), 2)

    def test_a_blocked_answer_of_its_own_runs_once(self):
        for evidence in ({}, {"origin": {"kind": "human"}, "result_index": 0}):
            blocked = {**FORCED_BLOCKED, "origin": None, "result_index": 0, **evidence}
            self.assertEqual(self.ask(claude_out(blocked))["status"], "blocked")
            self.assertEqual(len(self.launch.calls), 1)

    def test_a_forced_done_answer_stands(self):
        done = {**FORCED_BLOCKED, "structured_output": DONE_OUT["structured_output"]}
        self.assertEqual(self.ask(claude_out(done))["status"], "done")
        self.assertEqual(len(self.launch.calls), 1)

    def test_a_run_past_its_time_limit_is_retried_once_then_stops_its_ticket(self):
        # #465: a run the launch stopped at its time limit is a failed run
        late = nf.Ran("", "", -15, 1000, late=True)
        self.assertEqual(self.ask(late, claude_out(DONE_OUT))["status"], "done")
        self.assertEqual(self.paused, [nf.AGENT_RETRY])
        self.assertIn("run stopped at its time limit", self.n.lines[1])
        self.assertIn("ran past its time limit", self.n.lines[2])
        with self.assertRaises(nf.TicketStop) as e:
            self.ask(late, late)
        reason = nf.reason_of(e.exception)
        self.assertEqual(reason.kind, "agent-error")
        self.assertIn("code agent run failed twice: claude -p ran past its time limit", reason)

    def conflicted_repo(self):
        """self.wt as a repo on a branch whose rebase onto main stops on a conflict."""
        identity(self)
        git("init", "-q", "-b", "main", cwd=self.wt)
        commit(self.wt, {"a.txt": "1\n"}, "one")
        git("checkout", "-qb", "b", cwd=self.wt)
        commit(self.wt, {"a.txt": "2\n"}, "two")
        git("checkout", "-q", "main", cwd=self.wt)
        commit(self.wt, {"a.txt": "3\n"}, "three")
        git("checkout", "-q", "b", cwd=self.wt)

    def rebasing(self):
        return (self.wt / ".git" / "rebase-merge").exists()

    def test_the_retry_of_a_run_past_its_time_limit_starts_from_a_clean_worktree(self):
        # #465: the stopped run may leave git's index lock and a rebase it started
        self.conflicted_repo()

        def stalls(_):
            subprocess.run(["git", "rebase", "main"], check=False, cwd=self.wt, capture_output=True)
            (self.wt / ".git" / "index.lock").write_text("")
            return nf.Ran("", "", -15, 3 * 60 * 60 * 1000, late=True)

        def clean(_):
            seen.append((self.rebasing(), (self.wt / ".git" / "index.lock").exists()))
            return claude_out(DONE_OUT)

        seen, kinds = [], {}

        def log(msg, terminal=True, kind=None):
            self.n.lines.append(msg)
            kinds[msg] = kind

        self.n.say.log = log
        self.assertEqual(self.ask(stalls, clean)["status"], "done")
        self.assertEqual(seen, [(False, False)])
        late = [x for x in self.n.lines if "time limit" in x]
        self.assertIn("#1 code agent run stopped at its time limit after 180 min", late[0])
        self.assertIn("removed git's index lock, aborted a rebase", late[0])
        self.assertIsNone(kinds[late[0]])  # a note: its retry may still answer

    def test_a_rebase_the_script_started_before_the_run_stays_for_its_retry(self):
        # the rebase agent runs inside the script's rebase: its retry needs it
        self.conflicted_repo()
        subprocess.run(["git", "rebase", "main"], check=False, cwd=self.wt, capture_output=True)
        late = nf.Ran("", "", -15, 1000, late=True)
        seen = []
        self.ask(late, lambda _: seen.append(self.rebasing()) or claude_out(DONE_OUT))
        self.assertEqual(seen, [True])

    def test_signed_out_still_stops_the_night(self):
        self.signed_in = False
        with self.assertRaises(nf.NightStop) as e:
            self.ask(CRASH)
        self.assertIn("claude -p is not signed in", str(e.exception))


class SignedIn(unittest.TestCase):
    def test_signed_in_is_what_claude_auth_status_says(self):
        self.assertFalse(nf.claude_signed_in(lambda *a: '{"loggedIn": false}'))
        self.assertTrue(nf.claude_signed_in(lambda *a: '{"loggedIn": true}'))
        self.assertFalse(nf.claude_signed_in(mock.Mock(side_effect=RuntimeError("x"))))


class NowHook(unittest.TestCase):
    """#425: the Bash hook that keeps an agent's command never blocks one, and writes nothing
    outside a night's agent run."""

    def hook(self, stdin, now=None):
        env = {k: v for k, v in os.environ.items() if k != nf.NOW}
        if now:
            env[nf.NOW] = str(now)
        return subprocess.run(
            [sys.executable, str(PLUGIN / "hooks" / "now.py")],
            check=False,
            input=stdin,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_outside_a_night_it_writes_nothing(self):
        p = self.hook(json.dumps({"tool_input": {"command": "ls"}}))
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_what_it_cannot_read_leaves_no_command_and_blocks_nothing(self):
        now = Path(tempfile.mkdtemp()) / "now"
        for stdin in ("not json", "{}", json.dumps({"tool_input": {}})):
            self.assertEqual(self.hook(stdin, now).returncode, 0, stdin)
        self.assertFalse(now.exists())
        self.assertIsNone(nf.running_command(nf.Agent(3, "build", 0.0, None, now)))
        self.assertIsNone(nf.running_command(nf.Agent(3, "build", 0.0, None)))

    def test_each_command_replaces_the_last(self):
        now = Path(tempfile.mkdtemp()) / "now"
        for cmd in ("npm ci", "npm test"):
            self.hook(json.dumps({"tool_input": {"command": cmd}}), now)
        self.assertEqual(nf.running_command(nf.Agent(3, "build", 0.0, None, now)), "npm test")


class ClaudeLaunch(unittest.TestCase):
    """#109, #263: the real launch gives each run its own TMPDIR and no port, and leaves
    nothing it started running, even in a session of its own."""

    AGENT = """
import json, os, subprocess, sys
tmp = os.environ["TMPDIR"]
open(os.path.join(tmp, "copy-of-data.txt"), "w").write("private")
sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
kids = [subprocess.Popen(sleep), subprocess.Popen(sleep, start_new_session=True)]
open(os.path.join(os.environ["PIDS"], "pids"), "w").write(" ".join(str(k.pid) for k in kids))
print(json.dumps({"structured_output": {"status": "done", "message": "ok"}}))
"""

    def setUp(self):
        self.n = agent_runs_night(view=nf.View(live=False))
        self.lines = self.n.lines
        self.pids = Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {"PIDS": str(self.pids)})
        env.start()
        self.addCleanup(env.stop)

    def launch(self, n, code, wt=None):
        cmd = nf.AgentCommand([sys.executable, "-c", code], n, "build")
        return self.n.agent_runs.launch(cmd, wt or Path(tempfile.mkdtemp()))

    def kids(self):
        return [int(p) for p in (self.pids / "pids").read_text().split()]

    def gone(self, pid):
        end = time.time() + 10
        while time.time() < end:
            if not nf.running_pid(pid):
                return True
            time.sleep(0.05)
        return False

    def test_a_run_leaves_no_process_and_the_ticket_no_temp_folder(self):
        self.n.agent_runs.open_tmp(3)
        tmp = self.n.agent_runs.tmp(3)
        r = self.launch(3, self.AGENT)
        self.assertEqual(r.code, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["structured_output"]["status"], "done")
        self.assertEqual((tmp / "copy-of-data.txt").read_text(), "private")  # its TMPDIR
        self.assertTrue(all(self.gone(p) for p in self.kids()), self.kids())
        self.assertIn("#3 code agent run left 2 process(es) running: stopped them", self.lines)
        self.assertEqual(self.n.agent_runs.launch.agents, {})
        self.n.agent_runs.close_tmp(3)
        self.assertFalse(tmp.exists())
        self.assertEqual(self.n.tickets.data["3"]["tmp"], "removed")

    def test_the_board_reads_the_command_the_agent_started(self):
        # #425: claude -p runs night-flow's Bash hook before each command; the run's
        # NIGHT_FLOW_NOW file then holds it, until the run ends
        go = Path(tempfile.mkdtemp()) / "go"
        hook = PLUGIN / "hooks" / "now.py"
        agent = f"""
import json, os, pathlib, subprocess, sys, time
cmd = {{"tool_input": {{"command": "npx playwright test\\n  --project=chromium"}}}}
subprocess.run([sys.executable, {str(hook)!r}], input=json.dumps(cmd), text=True, check=True)
while not pathlib.Path({str(go)!r}).exists():
    time.sleep(0.02)
print(json.dumps({{"structured_output": {{"status": "done", "message": "ok"}}}}))
"""
        ran = threading.Thread(target=self.launch, args=(3, agent))
        ran.start()
        seen, end = None, time.time() + 10
        while seen is None and time.time() < end:
            for a in self.n.agent_runs.running():
                seen = nf.running_command(a)
            time.sleep(0.02)
        go.write_text("")
        ran.join()
        self.assertEqual(seen, "npx playwright test --project=chromium")
        self.assertEqual(list(self.n.agent_runs.tmp(3).glob(".*.now")), [])

    def test_it_measures_the_run_s_wall_time(self):
        r = self.launch(
            3, "import sys, time; time.sleep(0.3); sys.stderr.write('boom'); sys.exit(2)"
        )
        self.assertEqual((r.stdout, r.stderr, r.code), ("", "boom", 2))
        self.assertGreaterEqual(r.wall_ms, 300)
        self.assertLess(r.wall_ms, 60000)

    def test_a_run_past_its_time_limit_is_stopped_with_what_it_started(self):
        # #465: a stalled claude -p (a hung stream, an MCP server that never starts) would
        # hold its ticket forever
        agent = self.AGENT.replace("print(", "import time; time.sleep(60); print(")
        with mock.patch.object(nf.agent_launch, "AGENT_TIME_LIMIT", 1):
            r = self.launch(3, agent)
        self.assertTrue(r.late)
        self.assertNotEqual(r.code, 0)
        self.assertLess(r.wall_ms, 30000)
        self.assertTrue(all(self.gone(p) for p in self.kids()), self.kids())
        self.assertEqual(self.n.agent_runs.launch.agents, {})

    def test_a_run_within_its_time_limit_is_not_late(self):
        self.assertFalse(self.launch(3, "print('{}')").late)

    def test_a_stopped_ticket_cleans_up_too(self):
        wt = Path(tempfile.mkdtemp())

        def build_ticket(i):
            self.launch(i.number, self.AGENT, wt)
            raise nf.TicketStop("gate `lint` failed")

        stops = mock.Mock()
        stops.stop_ticket = lambda n, reason, *a: self.n.tickets.stopped(n, reason)
        stops.stopping.return_value = False
        queue_of = nf.QueueOf(self.n.agent_runs, 1, threading.Lock())
        queue = nf.Queue(self.n.say, self.n.view, self.n.tickets, None, stops, queue_of)
        queue.work(issue(4), build_ticket)
        self.assertEqual(self.n.tickets.data["4"]["status"], "stopped")
        self.assertEqual(self.n.tickets.data["4"]["tmp"], "removed")
        self.assertFalse(self.n.agent_runs.tmp(4).exists())
        self.assertTrue(all(self.gone(p) for p in self.kids()))

    def test_each_fake_night_has_its_own_run_mark(self):
        # a night's cleanup stops every process with its mark: two test runs at once must
        # not stop each other's agents
        marks = {agent_runs_night().agent_runs.mark(), self.n.agent_runs.mark()}
        marks.add(fix_night().agent_runs.mark())
        self.assertEqual(len(marks), 3)

    def test_a_resumed_night_removes_what_a_cut_off_start_left(self):
        left = self.n.agent_runs.tmp(5)
        left.mkdir(parents=True)
        mark = {nf.RUN_MARK: f"{self.n.agent_runs.mark(5)}build-1"}
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            env={**os.environ, **mark},
            start_new_session=True,
        )
        self.addCleanup(sleeper.kill)
        self.n.agent_runs.clear_tmp()
        self.assertFalse(left.exists())
        self.assertTrue(self.gone(sleeper.pid))
        self.assertIn(
            "stopped 1 process(es) an earlier start of this night left running", self.lines
        )

    def test_an_agent_run_gets_no_port_variable(self):
        # #263: agents start no servers, so no ticket gets a port of its own
        wt = Path(tempfile.mkdtemp())
        self.n.agent_runs.open_tmp(1)
        code = (
            "import os; open('env.txt', 'w')"
            ".write(' '.join(k for k in os.environ if k.split('_')[-1] == 'PORT'))"
        )
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PORT", None)
            self.launch(1, code, wt)
        self.assertEqual((wt / "env.txt").read_text(), "")
        self.assertEqual(self.n.agent_runs.env(wt)["CI"], "1")
        self.assertNotIn("PORT", self.n.agent_runs.env(wt, setup=True))

    def test_an_agent_s_commit_signs_nothing_and_keeps_the_owner_s_other_config(self):
        # #464: the owner's gpg would wait on a pinentry no one sees
        identity(self)
        wt = Path(tempfile.mkdtemp()) / "repo"
        wt.mkdir()
        git("init", "-q", cwd=wt)
        hostile_config(wt, "gpgsign")
        owner = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "x.y", "GIT_CONFIG_VALUE_0": "z"}
        with mock.patch.dict(os.environ, owner):
            env = {k: v for k, v in {**os.environ, **self.n.agent_runs.env(wt)}.items() if v}
        run = {"cwd": wt, "env": env, "capture_output": True, "text": True}
        made = subprocess.run(["git", "commit", "-qm", "a", "--allow-empty"], check=False, **run)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertEqual(subprocess.run(["git", "config", "x.y"], check=True, **run).stdout, "z\n")

    def test_an_older_git_signs_nothing_either_and_an_odd_count_is_no_crash(self):
        # git before 2.31 reads no GIT_CONFIG_COUNT, only GIT_CONFIG_PARAMETERS
        wt = Path(tempfile.mkdtemp())
        owner = {"GIT_CONFIG_COUNT": "lots", "GIT_CONFIG_PARAMETERS": "'x.y=z'"}
        with mock.patch.dict(os.environ, owner):
            env = self.n.agent_runs.env(wt)
        self.assertEqual(env["GIT_CONFIG_PARAMETERS"], "'x.y=z' 'commit.gpgsign=false'")
        self.assertEqual(
            (env["GIT_CONFIG_COUNT"], env["GIT_CONFIG_KEY_0"]), ("1", "commit.gpgsign")
        )
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("GIT_CONFIG_PARAMETERS", None)
            env = self.n.agent_runs.env(wt)
        self.assertEqual(env["GIT_CONFIG_PARAMETERS"], "'commit.gpgsign=false'")

    def test_an_agent_run_waits_for_long_checks_in_the_foreground(self):
        # #417: no background commands, and a foreground check may run up to 30 minutes
        wt = Path(tempfile.mkdtemp())
        self.n.agent_runs.open_tmp(1)
        names = (
            "BASH_DEFAULT_TIMEOUT_MS",
            "BASH_MAX_TIMEOUT_MS",
            "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS",
        )
        code = (
            f"import os, json; json.dump([os.environ.get(k) for k in {names!r}], "
            "open('env.txt', 'w'))"
        )
        self.launch(1, code, wt)
        self.assertEqual(json.loads((wt / "env.txt").read_text()), ["1800000", "1800000", "1"])

    def test_no_agent_starts_after_ctrl_c(self):
        self.n.stopping = True  # Ctrl+C
        with self.assertRaises(nf.Stopped):
            self.launch(1, "print(1)")
        self.assertEqual(self.n.agent_runs.launch.agents, {})


if __name__ == "__main__":
    unittest.main()
