"""One agent run: its `claude -p` command, fenced by its environment, and its answer; and the
worktree made ready for its agents in that environment (envFiles, then setup)."""

import collections
import json
import os
import shlex
import shutil
from pathlib import Path

from .outside import Stop, TimedOut, fields, words_of
from .own_git import with_settings
from .repo import HANDOFF

PLUGIN = Path(__file__).resolve().parents[2]  # bin/nf/agent.py: the plugin's root

NOTES = ("decision", "by hand", "partial", "follow-up")  # the kinds of an agent's notes
# what every agent may answer: one of three statuses, its own words and notes for the owner
ANSWER = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "question", "blocked"]},
        "message": {"type": "string"},
        "notes": {
            "type": "array",
            "description": "For the owner, who reads them in the night PR, one line each. The "
            "whole list as it stands after your work, the still true ones in owner-notes.md "
            "included: each choice the ticket and spec didn't settle (decision), each criterion "
            "only the owner can check (by hand, with what to do), and what the ticket asks for and "
            "the change leaves undone, such as a criterion met only in part, whatever the reason "
            "(partial, with what is asked and what is left out, until it is done: the issue stays "
            "open). It replaces the list so far: an empty one drops every note, and without this "
            "field that list stays. Besides the list, each thing you found worth doing outside "
            "this change (follow-up, with a few-word topic: one follow-up per topic). Name no "
            ".night-flow file.",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(NOTES)},
                    "topic": {"type": "string"},
                    "text": {"type": "string"},
                },
                "required": ["kind", "text"],
            },
        },
    },
    "required": ["status", "message"],
}
# what a step's agent also answers, by its Step's `gives`: the only fields of a skill's answer
# this code reads besides ANSWER's, so a skill asks for any other only "if your answer takes" it
GIVES = {
    "findings": {"type": "array", "items": {"type": "string"}},
    "checks": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "exit": {"type": "integer"},
                "tail": {"type": "string"},
            },
        },
    },
    "left": {
        "type": "array",
        "description": "Each finding you didn't fix, by its number, and why in one line, for the "
        "owner, who reads it in the night PR. None left: an empty list.",
        "items": {
            "type": "object",
            "properties": {"finding": {"type": "integer"}, "why": {"type": "string"}},
            "required": ["finding", "why"],
        },
    },
}

# the fence: no GitHub token reaches an agent, its pushes to origin go to a path that is no
# repo (the empty value first drops a push URL the repo's own config sets), a push over HTTPS
# finds no stored credentials, and its ssh refuses every push (NO_PUSH_SSH), whatever the URL
TOKENS = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
NO_PUSH = "/dev/null/night-flow-agents-do-not-push"
NO_PUSH_SSH = Path(__file__).with_name("no-push-ssh.sh")
FENCE_GIT = (
    ("remote.origin.pushurl", ""),
    ("remote.origin.pushurl", NO_PUSH),
    ("credential.helper", ""),  # an empty value drops every helper the owner's config sets
    ("commit.gpgsign", "false"),  # the owner's gpg would wait on a pinentry no one sees
)
# the Python environment night-flow was started from: its packages would hide the worktree's
OWN_PYTHON = ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "__PYVENV_LAUNCHER__")
VENV = ".venv"  # a Python worktree's own environment, which its setup makes
FOREGROUND = {
    "CI": "1",  # test tools skip watch modes and prompts
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",  # a background wait would end the turn early
    "BASH_DEFAULT_TIMEOUT_MS": str(30 * 60 * 1000),
    "BASH_MAX_TIMEOUT_MS": str(30 * 60 * 1000),
    "GIT_TERMINAL_PROMPT": "0",
    "NIGHT_FLOW_AGENT": "1",  # hooks/fence.py holds for this run; the old code's guard doesn't
}

# an agent's answer: `status` done, question or blocked; `words` its own; `notes` for the owner,
# None when it gave none; `findings` a review's; `checks` the code agent's check record; `left`
# the findings a fix agent didn't fix ({finding: its number, why}); `cost` in USD
Answer = collections.namedtuple("Answer", "status words notes findings checks left cost")


def schema(step):
    if not step.gives:
        return ANSWER
    return {
        **ANSWER,
        "properties": {**ANSWER["properties"], step.gives: GIVES[step.gives]},
        "required": [*ANSWER["required"], step.gives],
    }


def fenced_env(folder, n, wt):
    """The environment of an agent run on ticket `n` in worktree `wt` of the night folder
    `folder`: no GitHub token and an empty gh config, a push URL that can't push, its own temp
    folder, and the worktree's own venv, once its setup made one, not the Python environment
    night-flow was started from."""
    env = {k: v for k, v in os.environ.items() if k not in (*TOKENS, *OWN_PYTHON)}
    active = os.environ.get("VIRTUAL_ENV")
    if active:
        path = env.get("PATH", "").split(os.pathsep)
        env["PATH"] = os.pathsep.join(p for p in path if Path(p) != Path(active, "bin"))
    venv = wt / VENV / "bin"
    if venv.is_dir():
        env["PATH"] = os.pathsep.join([str(venv), env.get("PATH", "")])
    gh, tmp = folder / "gh", folder / "tmp" / str(n)
    for d in (gh, tmp):
        d.mkdir(parents=True, exist_ok=True)
    env = with_settings(env, FENCE_GIT)
    return {**env, **FOREGROUND, **ssh(env), "GH_CONFIG_DIR": str(gh), "TMPDIR": str(tmp)}


def ssh(env):
    """git's ssh for an agent: NO_PUSH_SSH, which runs the owner's own ssh command (from `env`,
    else core.sshCommand, else ssh) for anything but a push."""
    own = env.get("GIT_SSH_COMMAND") or (shlex.quote(env["GIT_SSH"]) if env.get("GIT_SSH") else "")
    return {
        "GIT_SSH_COMMAND": f"sh {shlex.quote(str(NO_PUSH_SSH))}",
        "NIGHT_FLOW_SSH": own,
        "GIT_SSH_VARIANT": env.get("GIT_SSH_VARIANT", "ssh"),  # no `-G` probe of the wrapper
    }


def brief(step, n, wt, line=""):
    """The prompt of `step`'s agent on `n`: its skill, `line`, then the handoff files of the
    step's that this run has in `wt` (#459), so its first read never fails on a missing one."""
    have = [name for name in step.reads if (wt / HANDOFF / name).is_file()]
    files = ", ".join(f"`{name}`" for name in have) or "none"
    said = [f"/night-flow:{step.skill} {n}", line, f"Your handoff files, in `{HANDOFF}/`: {files}."]
    return "\n\n".join(x for x in said if x)


def command(step, n, wt, cfg, line=""):
    # --strict-mcp-config drops the repo's own .mcp.json too, unless it is named here
    mcp = wt / ".mcp.json"
    return [
        "-p",
        brief(step, n, wt, line),
        *(["--mcp-config", str(mcp)] if mcp.exists() else []),
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--plugin-dir",
        str(PLUGIN),
        "--model",
        cfg["model"],
        "--permission-mode",
        "auto",
        "--permission-prompts",
        "none",
        "--max-budget-usd",
        str(cfg["maxBudgetUsd"]),
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema(step)),
    ]


def spent(out):
    """Whether a failed claude -p printed a run that cost money: it ran and ended, on its
    budget say, so its failure is its answer, and running it again would spend as much."""
    return (fields(out).get("total_cost_usd") or 0) > 0


def in_budget(n, out):
    """Stop when what claude -p printed says it used up maxBudgetUsd: that is about ticket `n`,
    not about a service every ticket needs, so no other ticket's stop is the same."""
    data = fields(out)
    spent_all = data.get("subtype") == "error_max_budget_usd"
    if spent_all or data.get("terminal_reason") == "budget_exhausted":
        raise Stop(words_of("", out), f"#{n} used up its maxBudgetUsd")


def notes_of(got):
    """The notes of the answer `got`, or None when it has no list of them."""
    given = got.get("notes")
    if given is None:
        return None
    return [x for x in given if isinstance(x, dict) and x.get("kind") in NOTES]


def run(night, step, n, wt, line=""):
    """Run `step`'s agent of the night `night` on ticket `n` in worktree `wt`, on the night's
    settings, `line` the facts its skill reads after its name; return its Answer. A run with
    no answer raises Stop with what claude printed. One that hit its time limit runs once
    more, from where it started (again())."""
    cmd = command(step, n, wt, night.config, line)
    place = night.repo.place(wt)
    files = {p.name: p.read_bytes() for p in (wt / HANDOFF).glob("*") if p.is_file()}

    def failed(out):
        in_budget(n, out)
        return spent(out)

    def answered():
        env = fenced_env(night.folder, n, wt)
        return night.outside.call("claude", cmd, cwd=wt, env=env, check=failed)

    try:
        out = answered()
    except TimedOut as e:
        who = n if isinstance(n, int) else "night"  # the night's review and fix run on its id
        night.events.log(who, "agent run again", step=step.name, words=e.words)
        shutil.rmtree(night.folder / "tmp" / str(n), ignore_errors=True)
        again(night, who, wt, place, files)
        out = answered()
    try:
        data = json.loads(out)
    except ValueError:
        raise Stop(f"the {step.name} printed no answer: {out.strip()[-300:]}") from None
    got = data.get("structured_output") if isinstance(data, dict) else None
    if not isinstance(got, dict):
        in_budget(n, out)
        raise Stop(f"the {step.name} gave no answer: {words_of('', out)[-300:]}")
    return Answer(
        got.get("status"),
        got.get("message", ""),
        notes_of(got),
        got.get("findings") or [],
        got.get("checks") or [],
        [x for x in got.get("left") or [] if isinstance(x, dict)],
        data.get("total_cost_usd") or 0,
    )


def again(night, n, wt, place, files):
    """Worktree `wt` made anew and ready for ticket `n`'s agent, as a run that hit its time limit
    found it: its branch at `place`, with the rebase that was in progress, and its handoff
    `files` ({name: bytes})."""
    night.repo.anew(wt, place)
    ready(night, n, wt)
    night.repo.undo(wt)  # what setup changed was settled before
    (wt / HANDOFF).mkdir(exist_ok=True)
    for name, data in files.items():
        (wt / HANDOFF / name).write_bytes(data)
    if place.onto:
        night.repo.rebase(wt, place.onto)


def ready(night, n, wt):
    """Make the new worktree `wt` ready for ticket `n`'s agents: copy into it each git-ignored
    file of the checkout that envFiles names (a file not copied is an event), then run the
    config's setup there in the agents' environment. A setup that fails raises Stop with its
    words: it is the owner's command, so it isn't tried again."""
    names = night.config["envFiles"]
    if names:
        out = night.repo.git(
            "ls-files", "-z", "--others", "--ignored", "--exclude-standard",
            "--", *(f":(literal){name}" for name in names),
        )  # fmt: skip
        ignored = set(out.split("\0"))
        for name in names:
            if name not in ignored or not (night.repo.top / name).is_file():
                night.events.log(n, "env file not copied", file=name)
                continue
            (wt / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(night.repo.top / name, wt / name)
    setup, env = night.config["setup"], fenced_env(night.folder, n, wt)
    if setup:
        try:
            night.outside.call("sh", ["-c", setup], cwd=wt, env=env, check=True)
        except Stop as e:
            raise Stop(f"setup failed: {e.words}", f"setup failed: {e.same}") from None
