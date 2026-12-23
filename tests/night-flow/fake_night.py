"""The repo and the GitHub a whole fake night runs on: a real clone of a bare origin with a CI
workflow, and a FakeWorld with the night's tickets queued."""

import fakes  # noqa: F401  # first: it puts bin/ on the path
from fake_repo import cloned
from fake_world import FakeWorld
from nf.github import STOPPED, TONIGHT

CI = (
    "name: CI\non: pull_request\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
    "    steps:\n      - run: npm test\n"
)
BASE = {
    "README.md": "# app\n",
    "src/app.js": "export const app = 1\n",
    ".github/workflows/ci.yml": CI,
}


def ticket_body(n):
    return f"Make t{n}.\n\n## Acceptance criteria\n\n- [ ] `t{n}()` returns {n}\n"


def world_of(test, tickets, files=None):
    """(root, the clone, its FakeWorld) for `test`: `tickets` open with the night's label."""
    root, origin, top = cloned(test, {**BASE, **(files or {})}, push=("main",), name="app")
    world = FakeWorld(origin)
    world.labels.update({TONIGHT: "night-flow", STOPPED: "night-flow"})
    for n in tickets:
        world.issue(n, f"Ticket {n}", ticket_body(n), labels=[TONIGHT])
    return root, top, world
