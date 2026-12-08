"""What the night-flow tests share: the package, patch_all, a bare Night, a real git repo, a fake night folder and a fake GitHub."""

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


sys.path.insert(0, str(HERE))
import nightflow as nf  # noqa: E402

MODULES = [nf] + [m for k, m in sorted(sys.modules.items()) if k.startswith("nightflow.")]


class patch_all:
    """mock.patch.object for a name in every nightflow module that holds it: each module that
    imported the name has its own reference, so the script's one global is now several. Raises
    if no module has it."""

    def __init__(self, name, new=mock.DEFAULT, **kwargs):
        original = getattr(nf, name)
        self.holders = [m for m in MODULES if m.__dict__.get(name, self) is original]
        self.name, self.new, self.kwargs, self.patchers = name, new, kwargs, []

    def start(self):
        first = mock.patch.object(self.holders[0], self.name, self.new, **self.kwargs)
        value = first.start()
        rest = [mock.patch.object(m, self.name, value) for m in self.holders[1:]]
        for p in rest:
            p.start()
        self.patchers = [first, *rest]
        return value

    def stop(self):
        for p in reversed(self.patchers):
            p.stop()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


def bare_night():
    """A Night of "o/r" with its folder in a new temp home (no network); each test sets what
    else it needs. Its view prints plain lines, as when piped."""
    home = Path(tempfile.mkdtemp())
    sources = dict.fromkeys(nf.DEFAULTS, "default")  # where each of n.cfg's settings came from
    with mock.patch.object(nf.Path, "home", lambda: home):
        n = nf.Night("o/r", "2026-12-06", dict(nf.DEFAULTS), sources, list(nf.MERGE_METHODS))
    n.view = nf.View(live=False)
    n.github = nf.GitHub(log=lambda msg: n.log(msg, kind="github"))  # n.log: each test's own
    return n


def pr_ticket(pr, number=None):
    """The Ticket record of a test's PR `pr`: what the CI wait takes."""
    return nf.Ticket(number, Path("."), None, pr)


def git(*args, cwd):
    return subprocess.run(
        ["git", "-c", "core.editor=true", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit(repo, files, msg):
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    git("add", "-A", cwd=repo)
    git("commit", "-qm", msg, cwd=repo)


def fix_night(cap=nf.CAP, **cfg):
    n = bare_night()
    n.cfg, n.cap = {**nf.DEFAULTS, **cfg}, cap
    n.date, n.base = "2026-12-06", "night/2026-12-06"
    n.log = lambda msg, *a, **k: None
    n.state = Path(tempfile.mkdtemp())
    return n


def identity(test):
    """A git author and committer for a test that commits: a CI runner has none (macOS git
    makes one up, so such a test passes there without)."""
    who = {
        f"GIT_{r}_{k}": v
        for r in ("AUTHOR", "COMMITTER")
        for k, v in (("NAME", "t"), ("EMAIL", "t@t"))
    }
    env = mock.patch.dict(os.environ, who)
    env.start()
    test.addCleanup(env.stop)


OLD_TEST = "it('caps the size', () => {\n  expect(size).toBeLessThan(500)\n})\n"


NEW_TEST = "it('sums', () => {\n  expect(sum(1, 2)).toBe(3)\n})\n"


def night_state(results=None, log=(), runs=None, snapshot=None, fix=None):
    """A night's state folder from fake files, as the report reads them."""
    state = Path(tempfile.mkdtemp()) / "2026-12-06"
    (state / "runs").mkdir(parents=True)
    (state / "results.json").write_text(json.dumps(results or {}))
    (state / "night.log").write_text("".join(line + "\n" for line in log))
    tickets = sorted(int(k) for k in results or {} if k != "_night")
    (state / "snapshot.json").write_text(json.dumps(snapshot or {"tickets": tickets}))
    for i, (name, data) in enumerate((runs or {}).items()):
        f = state / "runs" / name
        f.write_text(json.dumps(data))
        os.utime(f, (1000 + i, 1000 + i))  # oldest first, in the order given
    if fix:
        (state / "fix.json").write_text(json.dumps(fix))
    return state


class FakeGitHub:
    """A night's GitHub, answering each call by the first key found in its arguments."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def json(self, *args):
        self.calls.append(" ".join(args))
        for key, value in self.answers.items():
            if any(key in a for a in args):
                if isinstance(value, Exception):
                    raise value
                return value
        return None

    def gh(self, *args, **k):
        return self.json(*args)

    quiet = gh
