"""The night's settings: five keys in the repo's one file, ~/.night-flow/<owner>-<repo>/config.json,
which `night-flow config --v2` shows and sets. Other keys in it (the old code's) are left alone."""

import json
import shlex
from pathlib import PurePath

from .outside import Stop

FILE = "config.json"
DEFAULTS = {
    "model": "claude-opus-5-5",  # every agent run's
    "maxBudgetUsd": 5,  # the most each agent run may spend, in USD
    "maxFixTries": 2,  # tries of each kind on one branch: review fixes, CI fixes, rebases
    "setup": "",  # the shell command run in each worktree before its agents (say `npm ci`)
    "envFiles": [],  # git-ignored files copied from the checkout into each worktree
}
REPO_FILE = ".night-flow.json"  # an old place for settings, in the repo: never read


def wrong(key, value):
    """Why `value` can't be setting `key`, or ""."""
    if key == "model" and not (isinstance(value, str) and value):
        return '"model" must be a model name, like "claude-opus-5-5"'
    if key == "maxBudgetUsd" and (type(value) not in (int, float) or value <= 0):
        return '"maxBudgetUsd" must be a number of dollars, more than 0'
    if key == "maxFixTries" and (type(value) is not int or value < 0):  # True is an int too
        return '"maxFixTries" must be a whole number, 0 or more'
    if key == "setup" and not isinstance(value, str):
        return '"setup" must be a shell command, like "npm ci"'
    if key == "envFiles" and not (isinstance(value, list) and all(map(inside, value))):
        return '"envFiles" must be a list of paths from the repo\'s root, like [".env.test"]'
    return ""


def inside(path):
    """`path` is a path from the repo's root that stays inside the repo."""
    p = isinstance(path, str) and path and PurePath(path)
    return bool(p) and not p.is_absolute() and ".." not in p.parts


def read(path):
    """The JSON object in `path`, {} when it is missing or empty; Stop when it isn't one."""
    try:
        text = path.read_text() if path.exists() else ""
        data = json.loads(text) if text.strip() else {}
    except (OSError, ValueError) as e:
        raise Stop(f"{path}: can't read it as JSON: {e}") from None
    if not isinstance(data, dict):
        raise Stop(f'{path}: must be a JSON object, like {{"maxFixTries": 1}}')
    return data


def load(folder):
    """The settings in the repo's folder `folder` (where its nights are), over the defaults;
    Stop when one is wrong."""
    path, cfg = folder / FILE, dict(DEFAULTS)
    for key, value in read(folder / FILE).items():
        if key in DEFAULTS:
            why = wrong(key, value)
            if why:
                raise Stop(f"{path}: {why}")
            cfg[key] = value
    return cfg


def put(folder, key, text):
    """`config set KEY VALUE`: write one setting (VALUE as JSON, else a plain string; null
    removes it); return the line saying what changed. Stop on an unknown key or a wrong value."""
    if key not in DEFAULTS:
        raise Stop(f"{key} is no setting; the settings: {', '.join(DEFAULTS)}")
    try:
        value = json.loads(text)
    except ValueError:
        value = text
    path = folder / FILE
    data = read(path)
    if value is None:
        data.pop(key, None)
    elif wrong(key, value):
        raise Stop(wrong(key, value))
    else:
        data[key] = value
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    if value is None:
        return f"removed {key} from {path}"
    return f"{key} is now {json.dumps(value)} in {path}"


def lines(folder):
    """What `config --v2` shows: the file, then each setting, its value and whether it is set."""
    have = read(folder / FILE)
    cfg = load(folder)
    width = max(map(len, DEFAULTS))
    return [
        f"settings, from {folder / FILE} (`night-flow config --v2 set KEY VALUE`, null removes):",
        *(
            f"  {k:<{width}}  {json.dumps(cfg[k])}  ({'set' if k in have else 'default'})"
            for k in DEFAULTS
        ),
    ]


def to_move(top, folder):
    """When the checkout `top` has a .night-flow.json whose settings differ from the config:
    a line saying it is ignored, then the command that moves each; else none."""
    path = top / REPO_FILE
    if not path.is_file():
        return []
    try:
        theirs = read(path)
    except Stop as e:
        return [f"{e.words}; night-flow never reads it: delete it"]
    cfg = load(folder)
    moves = [
        f"  night-flow config --v2 set {k} {shlex.quote(json.dumps(v))}"
        for k, v in theirs.items()
        if k in DEFAULTS and v != cfg[k] and not wrong(k, v)
    ]
    if not moves:
        return []
    return [
        f"{path} is ignored: settings come only from {folder / FILE}. Move them with:",
        *moves,
        f"then delete {REPO_FILE}.",
    ]
