"""The clock and claude -p in memory for the tests: FakeClock, FakeLaunch and the answers
claude -p prints."""

import collections
import json

from fakes import nf

# what claude -p 2.1 printed for `--max-budget-usd 0.0001` (trimmed): exit 1, no structured_output
BUDGET = {
    "type": "result",
    "subtype": "error_max_budget_usd",
    "is_error": True,
    "terminal_reason": "budget_exhausted",
    "errors": ["Reached maximum budget ($0.0001)"],
    "total_cost_usd": 0.0079602,
}


# #417: the agent ended its turn to wait for a background command, so claude -p forced its
# answer; it came back when the command's notification started a turn of its own
FORCED_BLOCKED = {
    "structured_output": {"status": "blocked", "message": "told to stop before the work was done"},
    "origin": {"kind": "task-notification"},
    "result_index": 1,
    "total_cost_usd": 0.1,
}


DONE_OUT = {"structured_output": {"status": "done", "message": "ok"}, "total_cost_usd": 0.1}


# a usage-limit refusal, in the shape claude -p 2.1 documents: api_error and rate_limit_info
def limited(reset, text="You've hit your session limit · resets 5am"):
    return {
        "type": "result",
        "subtype": "success",
        "is_error": True,
        "result": text,
        "api_error": "usage_limit_reached",
        "api_error_params": {"rate_limit_info": {"status": "rejected", "resetsAt": reset}},
    }


class FakeClock:
    """The clock a wait runs on, in memory: now() is seconds from `start`, and sleep() jumps
    it on at once. `slept`: each sleep, in order."""

    def __init__(self, start=0.0):
        self.at, self.slept = start, []

    def now(self):
        return self.at

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.at += seconds


# one run the fake launch was asked for, read back from its command line: the ticket's number,
# the worktree, the agent's prompt, its step's run name, its answer schema and the model
Asked = collections.namedtuple("Asked", "ticket worktree prompt kind schema model")


def claude_out(data, code=None):
    """What claude -p prints for `data` (a JSON object): exit 0 with a structured answer, else 1."""
    if code is None:
        code = 0 if "structured_output" in data else 1
    return nf.Ran(json.dumps(data), "", code)


CRASH = nf.Ran("oops", "connection reset", 1)  # not JSON: claude -p crashed, or the network went


class FakeLaunch:
    """claude -p in memory, the other adapter of the agent run's launch. Each run answers the
    next of `answers`, the last one again once they run out (a plain done with none): a dict
    is the agent's structured answer, a Ran what claude -p printed (see claude_out), an
    exception is raised, and a function is called with the run's Asked and answers in turn.
    `calls`: each run's Asked, in order; `agents`: none ever runs as a process."""

    def __init__(self, *answers):
        self.answers = list(answers) or [{"status": "done", "message": "ok"}]
        self.calls, self.agents = [], {}

    def __call__(self, cmd, wt):
        argv = cmd.argv
        schema = json.loads(argv[argv.index("--json-schema") + 1])
        model = argv[argv.index("--model") + 1]
        asked = Asked(cmd.ticket, wt, argv[2], cmd.kind, schema, model)
        self.calls.append(asked)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(answer):
            answer = answer(asked)
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, nf.Ran):
            return answer
        return claude_out({"structured_output": answer, "total_cost_usd": 0.1})


def fake_agents(n, *answers):
    """Night parts `n`'s agents run on a FakeLaunch of `answers` (see there), their run files in
    its night folder; return the launch."""
    n.agent_runs.launch = FakeLaunch(*answers)
    return n.agent_runs.launch
