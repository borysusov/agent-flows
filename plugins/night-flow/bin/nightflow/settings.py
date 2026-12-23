"""The settings a night runs on: the files they come from, their checks, and what each
ticket's labels change."""

import fnmatch
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

from . import process
from .core import (
    DEFAULTS,
    DROPPED,
    HOME_DIR,
    IGNORED_CONFIG,
    LAPTOP_CONFIG,
    LOCKFILES,
    MODEL_SONNET,
    NODE_LOCKFILES,
    REPO_SETTINGS,
    SOLO,
    SONNET,
    STOP_LABEL,
    TESTS_OFF,
    TONIGHT,
)


def dropped_error(key):
    """Why a dropped setting (#197) is refused: what to do instead, and how to remove it."""
    return (
        f'"{key}" is no longer a setting: {DROPPED[key]}. Remove it with '
        f"`night-flow config --v1 set {key} null`"
    )


def config_error(cfg):
    """Why the config is wrong, or None."""
    for key in DROPPED:
        if key in cfg:
            return dropped_error(key)
    if not (isinstance(cfg["model"], str) and cfg["model"]):
        return '"model" must be a model name, like "claude-opus-5-5"'
    budget = cfg["maxBudgetUsd"]
    if type(budget) not in (int, float) or budget <= 0:
        return '"maxBudgetUsd" must be a number of dollars, more than 0'
    tries = cfg["maxFixTries"]
    if type(tries) is not int or tries < 0:  # not isinstance: True is an int too
        return '"maxFixTries" must be a whole number, 0 or more'
    checks = cfg["requiredChecks"]
    if checks is not None and not (
        isinstance(checks, list) and all(isinstance(c, str) and c for c in checks)
    ):
        return '"requiredChecks" must be a list of check names, like ["test"], or null'
    if not isinstance(cfg["setup"], str):
        return '"setup" must be a string'
    files = cfg["envFiles"]
    if not (isinstance(files, list) and all(inside_repo(f) for f in files)):
        return '"envFiles" must be a list of paths from the repo\'s root, like [".env.test"]'
    return None


def inside_repo(path):
    """`path` is a file path from the repo's root that stays inside the repo."""
    return (
        isinstance(path, str)
        and path != ""
        and not Path(path).is_absolute()
        and ".." not in Path(path).parts
    )


def read_config(path):
    """A config file's settings: {} when it's missing or empty. Exit with one line when it
    isn't a JSON object."""
    try:
        text = path.read_text() if path.exists() else ""
        data = json.loads(text) if text.strip() else {}
    except (OSError, ValueError) as e:  # a folder, not UTF-8, not JSON
        sys.exit(f"night-flow: {path}: can't read it as JSON: {e}")
    if not isinstance(data, dict):
        sys.exit(f'night-flow: {path}: must be a JSON object, like {{"maxFixTries": 1}}')
    return data


def repo_dir(home, repo):
    """This repo's folder under ~/.night-flow: its settings and its nights."""
    return home / HOME_DIR / repo.replace("/", "-")


PY_CONFIGS = ("pyproject.toml", "pytest.ini", "setup.cfg", "setup.py", "tox.ini")


class Lockfile(NamedTuple):
    """A project's lockfiles in one folder of the repo, and their install."""

    folder: str  # from the repo's root; "" at the root
    names: str  # one, or a pattern's several: "requirements-dev.txt, requirements.txt"
    install: str


def first_of_each_kind(top, folder, names_of):
    """The first lockfile of each kind (Node, Python) in `folder`, in LOCKFILES' order, from
    `names_of(pattern)`, the names there that match it. A Python lock and its pyproject.toml
    are one project: a second install of a kind would fight the first (#360)."""
    found, kinds = [], set()
    for pattern, cmd in LOCKFILES:
        kind = "node" if (pattern, cmd) in NODE_LOCKFILES else "python"
        names = names_of(pattern)
        if names and kind not in kinds:
            kinds.add(kind)
            here = Path(top) / folder
            found.append(Lockfile(folder, ", ".join(names), install(pattern, cmd, here, names)))
    return found


def root_lockfiles(top):
    """The first lockfile of each kind at the repo's root, so the first is `setup`'s."""
    return first_of_each_kind(
        top, "", lambda pattern: sorted(p.name for p in Path(top).glob(pattern) if p.is_file())
    )


def install(pattern, cmd, folder, names):
    """The install for the lockfiles `names` that match `pattern` in `folder`: LOCKFILES' `cmd`,
    with each requirements file and the dev tools a Python project leaves out. Every
    requirements*.txt goes into one install, with pytest when it runs the tests (#224)."""
    if pattern == "pyproject.toml":
        return pyproject_install(cmd, folder)
    if pattern == "requirements*.txt":
        return with_pytest(
            cmd.replace("{requirements}", " ".join(f"-r {n}" for n in names)), folder
        )
    return cmd


BELOW_HEADER = "lockfiles below the root, for a setup that installs each folder:"


def lockfiles_below(top):
    """The lockfiles git tracks below the repo's root, from LOCKFILES: the first of each kind
    in each folder, as at the root, by folder; [] outside a git repo. Prep proposes a monorepo
    `setup` from them (#294)."""
    found = {}
    for pattern, _ in LOCKFILES:
        r = process.try_run("git", "ls-files", "-z", "--", f"*/{pattern}", cwd=top)
        for path in sorted(r.stdout.split("\0") if not r.returncode else []):
            folder, _, name = path.rpartition("/")
            # git's `*` also crosses folders: `api/requirements/dev.txt` is no requirements*.txt
            if fnmatch.fnmatchcase(name, pattern):
                found.setdefault(folder, {}).setdefault(pattern, []).append(name)
    return [
        lock
        for folder in sorted(found)
        for lock in first_of_each_kind(top, folder, lambda p, f=folder: found[f].get(p, []))
    ]


ROOT_HEADER = "other lockfiles at the root, for a setup that chains their installs:"


def other_lockfiles_lines(root, below):
    """`night-flow config`'s lines for the lockfiles `setup` doesn't come from: the root's after
    the first (#360), then the ones below it (lockfiles_below()); no lines for none."""
    others = root[1:]
    root_lines = [f"  {x.names} -> {x.install}" for x in others]
    below_lines = [f"  {x.folder}: {x.names} -> {x.install}" for x in below]
    return ([ROOT_HEADER, *root_lines] if others else []) + (
        [BELOW_HEADER, *below_lines] if below else []
    )


def with_pytest(cmd, top):
    """A Python install plus pytest when pytest runs the repo's tests (a tests folder, and a
    Python config or test_*.py / *_test.py files in it): a project's requirements or package
    often leave it out (#181, #224, #240)."""
    py = any((top / f).is_file() for f in PY_CONFIGS)
    dirs = [top / d for d in ("tests", "test") if (top / d).is_dir()]
    named = any(next(d.rglob(g), None) for d in dirs for g in ("test_*.py", "*_test.py"))
    return cmd + " pytest" if dirs and (py or named) else cmd


def pyproject_install(cmd, top):
    """`pip install -e .` leaves out a project's dev tools: its `dev` extra when it has one,
    else pytest when pytest runs its tests (#181)."""
    text = (top / "pyproject.toml").read_text(errors="ignore")
    extras = re.search(r"^\[project\.optional-dependencies\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    if extras and re.search(r"^\s*\"?dev\"?\s*=", extras.group(1), re.M):
        return cmd.replace("-e .", "-e '.[dev]'")
    return with_pytest(cmd, top)


def settings_file(home, repo):
    """This repo's settings file: ~/.night-flow/<owner>-<repo>/config.json."""
    return repo_dir(home, repo) / REPO_SETTINGS


def ignored_files(top, home, repo):
    """A warning for each settings file night-flow no longer reads (#203): a committed
    .night-flow.json and the laptop-wide ~/.night-flow/config.json."""
    mine = settings_file(home, repo)
    return [
        f"{path} is ignored: settings come only from {mine}; move each key there with "
        "`night-flow config --v1 set <key> <value>`"
        for path in (top / IGNORED_CONFIG, home / LAPTOP_CONFIG)
        if path.is_file()
    ]


def load_config(top, home, repo=None, ruleset=(), root=None):
    """The settings a night runs on, and where each came from: the default, then what
    night-flow detects (the checks a ruleset requires, `setup` from the lockfile), then this
    repo's file under ~/.night-flow. `requiredChecks` from each adds to the others'. `root`:
    root_lockfiles(top), when the caller has it. Exit with one line on a wrong file."""
    layers = {}
    if ruleset:
        layers["ruleset"] = {"requiredChecks": sorted(ruleset)}
    root = root_lockfiles(top) if root is None else root
    if root:
        layers[root[0].names] = {"setup": root[0].install}
    if repo:
        path = settings_file(home, repo)
        layers["per-repo"] = read_config(path)
        error = config_error({**DEFAULTS, **layers["per-repo"]})
        if error:
            sys.exit(f"night-flow: {path}: {error}")
    cfg, sources = dict(DEFAULTS), dict.fromkeys(DEFAULTS, "default")
    for name, layer in layers.items():
        known = {k: v for k, v in layer.items() if k in DEFAULTS}  # an unknown key is ignored
        checks = known.pop("requiredChecks", None)
        cfg.update(known)
        sources.update(dict.fromkeys(known, name))
        if checks:
            add_checks(cfg, sources, checks, name)
    return cfg, sources


def add_checks(cfg, sources, checks, source):
    """Add `checks` from `source` to `cfg`'s requiredChecks: each layer's join the others',
    since GitHub refuses a merge without a ruleset's or protection's checks, whatever the
    per-repo file names. `sources` names every layer that added one."""
    have = cfg["requiredChecks"] or []
    if set(checks) <= set(have):
        return False
    known = sources["requiredChecks"]
    cfg["requiredChecks"] = sorted(set(have) | set(checks))
    sources["requiredChecks"] = source if known == "default" else f"{known}, {source}"
    return True


def settings_lines(cfg, sources, repo=None):
    """Every setting with its value and source, as `night-flow start` and `config` print them."""
    width = max(map(len, DEFAULTS))
    mine = f"~/{HOME_DIR}/{repo.replace('/', '-') if repo else '<owner>-<repo>'}/{REPO_SETTINGS}"
    return [
        "settings, each from the last of: default < detected (ruleset, lockfile) "
        f"< per-repo {mine}; requiredChecks from all of them",
        *(f"  {k:<{width}}  {json.dumps(cfg[k])}  ({sources[k]})" for k in DEFAULTS),
    ]


def settings_short(cfg, sources):
    """The settings that aren't defaults, in one short line for the board's header, e.g.
    `model m (per-repo) · requiredChecks check, e2e (ruleset)`; "" when all are defaults."""

    def value(v):
        if isinstance(v, list):
            return ", ".join(map(str, v)) or "none"
        return v if isinstance(v, str) else json.dumps(v)

    return " · ".join(
        f"{k} {value(cfg[k])} ({sources[k]})" for k in DEFAULTS if sources[k] != "default"
    )


def set_setting(path, key, text):
    """`night-flow config set KEY VALUE`: write one setting to this repo's file under
    ~/.night-flow (VALUE as JSON, else as a string; null removes the key). Return the line
    that says what changed; exit with one line on an unknown key or a wrong value."""
    if key in DROPPED and text != "null":
        sys.exit(f"night-flow: {key} not set: {dropped_error(key)}")
    if key not in DEFAULTS and key not in DROPPED:
        sys.exit(f"night-flow: unknown setting {key!r}; settings: {', '.join(DEFAULTS)}")
    try:
        value = json.loads(text)
    except ValueError:
        value = text  # a plain word, like a branch name or a command
    data = read_config(path)
    if value is None:  # removing a key can't make the file wrong
        data.pop(key, None)
    else:
        data[key] = value
        error = config_error({**DEFAULTS, **data})
        if error:
            sys.exit(f"night-flow: {key} not set: {error}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    if value is None:
        return f"removed {key} from {path}"
    return f"set {key} to {json.dumps(value)} in {path}"


def ticket_cfg(cfg, labels):
    """The config of one ticket's test writer and implementer: the model-sonnet label runs them
    on SONNET, for this ticket only."""
    return {**cfg, "model": SONNET} if MODEL_SONNET in labels else dict(cfg)


def unknown_labels(labels):
    """A ticket's night-flow: labels that mean nothing to the script, e.g. a typo."""
    known = {TONIGHT, SOLO, MODEL_SONNET, TESTS_OFF, STOP_LABEL}
    return sorted(x for x in labels if x.startswith("night-flow:") and x not in known)


def night_labels(labels):
    """The labels on a ticket that are the night's: its label, lanes and night-flow: settings.
    The stop label isn't one: it stays for the morning."""
    return sorted(
        x
        for x in labels
        if x != STOP_LABEL and (x == TONIGHT or x.startswith(("lane:", "night-flow:")))
    )


LANE_MARK = "night-flow lane"  # prep's description on each lane:* label it creates


def made_by_night(name, description):
    """A repo label night-flow made, so the night may delete it: its label, a night-flow:
    setting, or a lane:* label prep created (its description says so). Never a team's own."""
    return name != STOP_LABEL and (
        name == TONIGHT
        or name.startswith("night-flow:")
        or (name.startswith("lane:") and (description or "").startswith(LANE_MARK))
    )


def ticket_setup(cfg, labels):
    """What a ticket runs with, for results.json and the report: the test writer's model (None:
    the tests-off label, no test writer) and the implementer's. `cfg`: the ticket's."""
    return {"tests": None if TESTS_OFF in labels else cfg["model"], "build": cfg["model"]}


def setup_text(setup):
    """A ticket_setup() for the report, e.g. "no test agent, code agent claude-sonnet-5-5"."""
    tests = f"test agent {setup['tests']}" if setup["tests"] else "no test agent"
    return f"{tests}, code agent {setup['build']}"
