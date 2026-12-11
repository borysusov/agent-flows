"""GitHub in memory for the tests: FakeGitHub, the other adapter of nightflow.GitHub's seam."""

import contextlib
import json

CI = {"workflows": [{"path": ".github/workflows/ci.yml"}]}


class FakeGitHub:
    """GitHub in memory, the other adapter of nf.GitHub's seam, with no hooks. A call gets the
    answer of the longest key its arguments start with ("pr view 7" before "pr view"), else
    `default`. An answer is what `json` returns, and `gh` its text; an exception is raised; a
    function is called with the args and answers in turn (see in_turn). `calls`: the args of
    every call, in order; `once`: of those not safe to repeat (a merge, a comment). try_gh
    logs the error it swallows to `log`, as GitHub does (else nowhere). With a `world` (a
    fake_world.FakeWorld), a call no key answers goes to it, and its error raises as gh's would;
    to have the real GitHub's retries and waits too, use fake_world.behind_gh instead."""

    def __init__(self, answers=(), default=None, log=None, world=None):
        self.answers, self.default, self.world = dict(answers), default, world
        self.log = log or (lambda msg: None)
        self.calls, self.once = [], []
        self.is_down = False  # GitHub not answering: the queue starts no new ticket
        self.outage_waits = 0  # seconds its calls waited for GitHub to answer: a test sets it

    def gh(self, *args, safe_to_repeat=True):
        line = " ".join(map(str, args))
        self.calls.append(args)
        if not safe_to_repeat:
            self.once.append(args)
        keys = [k for k in self.answers if line.startswith(k)]
        if not keys and self.world:
            return self.from_world(args)
        answer = self.answers[max(keys, key=len)] if keys else self.default
        if callable(answer):
            answer = answer(args)
        if isinstance(answer, BaseException):
            raise answer
        if answer is None:
            return ""
        return answer if isinstance(answer, str) else json.dumps(answer)

    def from_world(self, args):
        from fakes import nf  # fakes imports this module

        r = self.world.run(args)
        if r.returncode:
            raise nf.process.failed(("gh", *args), r.stderr.strip())
        return r.stdout.strip()

    def json(self, *args):
        return json.loads(self.gh(*args) or "null")

    def rate_limit(self):
        return self.json("api", "rate_limit")

    def try_gh(self, *args, safe_to_repeat=True):
        try:
            return self.gh(*args, safe_to_repeat=safe_to_repeat)
        except RuntimeError as e:
            self.log(str(e))
            return ""

    def down(self):
        return self.is_down

    def waits_at_most(self, seconds):
        """No wait here to cap: a test sets outage_waits."""
        return contextlib.nullcontext()

    def waited(self):
        return self.outage_waits

    def sent(self, prefix):
        """The args of each call that starts with `prefix`, such as "pr merge" or "issue
        comment 7"."""
        return [c for c in self.calls if " ".join(map(str, c)).startswith(prefix)]


def in_turn(*answers):
    """An answer that is each of `answers` in turn, one per call, then the last one again."""
    left = list(answers)

    def answer(args):
        return left.pop(0) if len(left) > 1 else left[0]

    return answer
