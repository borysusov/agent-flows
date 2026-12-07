"""The shared runner: run any step's agent the same way and check its work."""

import collections

from .agents import Outcome, with_rules
from .core import TEST_WRONG, handoff
from .kinds import Reason
from .process import run
from .protected_lines import broken
from .text import cut
from .worktrees import head

# what a step's agent is given: `skill`, the night-flow skill it runs on the ticket; `task`,
# one line after it (or ""); `handoffs`, {handoff name: text} written in the worktree first
Brief = collections.namedtuple("Brief", "skill task handoffs")


def run_step(ask, step, n, wt, *, cfg=None, tests=None, guard=broken, known=""):  # noqa: PLR0913
    """Run `step`'s agent for ticket `n` in its worktree `wt`, then check its work: first the
    checks every step shares, then the step's own verify. Return Outcome(answer, problem):
    problem is a Reason, or None. `ask` makes the one `claude -p` call (Night.claude); `cfg` is
    the ticket's settings; `tests` the test writer's lines no agent may change; `known` the
    checks already failing on the default branch. A budget hit, a usage limit, Ctrl+C or a
    crash still raises from `ask`."""
    before = head(wt)
    brief = step.brief(n)
    for name, text in brief.handoffs.items():
        (wt / handoff(name)).write_text(text)
    prompt = f"/night-flow:{brief.skill} {n}" + (f"\n\n{brief.task}" if brief.task else "")
    answer = ask(
        n,
        wt,
        with_rules(prompt, known),
        step.ROLE,
        schema=step.SCHEMA,
        **({"cfg": cfg} if cfg else {}),
    )
    problem = shared_problem(step, wt, answer, guard(wt, before, tests or {}))
    return Outcome(answer, problem or step.verify(wt, before, answer))


def shared_problem(step, wt, answer, changed):
    """The checks every step shares, after its agent ran in `wt`: the test writer's lines
    are intact (`changed` names the files whose lines aren't), the agent didn't stop, and it
    left nothing uncommitted. A problem (a Reason), or None. No push needs no check here: the
    agent's command line and the guard hook refuse it before it happens."""
    status, message = answer.get("status"), answer.get("message", "")
    if changed:
        return Reason("tests-changed", f"the {step.NAME} changed the acceptance tests: {changed}")
    if status == TEST_WRONG:
        return Reason("test-wrong", f"the {step.NAME} says a test is wrong: {message}")
    if status not in step.DONE:
        return Reason("question", f"the {step.NAME} says {status}: {message}")
    left = run("git", "status", "--porcelain", "--untracked-files=no", cwd=wt)
    if left:
        return Reason(
            "no-change", f"the {step.NAME} left changes it didn't commit: {cut(left, 200)}"
        )
    return None
