"""The settings a night runs on: the files they come from, their checks, and what each ticket's labels change."""

import json
import re
import sys
from pathlib import Path

from .core import (
    DEFAULTS,
    HOME_DIR,
    LAPTOP_CONFIG,
    LAPTOP_KEYS,
    LOCKFILES,
    MODEL_SONNET,
    REPO_CONFIG,
    REPO_SETTINGS,
    ROLES,
    SOLO,
    SONNET,
    TESTS_OFF,
    try_run,
)


def models_error(cfg):
    """Why `models` in the config is wrong, or None. A typo'd role would silently use `model`."""
    models = cfg["models"]
    if not isinstance(models, dict):
        return '"models" must be an object like {"build": "<model>"}'
    bad = sorted(set(models) - set(ROLES))
    if bad:
        return f'unknown role in "models": {", ".join(bad)} (roles: {", ".join(ROLES)})'
    empty = sorted(role for role, m in models.items() if not (isinstance(m, str) and m))
    return f'"models" needs a model name for: {", ".join(empty)}' if empty else None


def config_error(cfg):
    """Why the config is wrong, or None."""
    cap = cfg["cap"]
    if type(cap) is not int or cap < 1:
        return '"cap" must be a whole number, 1 or more'
    if not (isinstance(cfg["model"], str) and cfg["model"]):
        return '"model" must be a model name, like "claude-opus-5-5"'
    budget = cfg["maxBudgetUsd"]
    if type(budget) not in (int, float) or budget <= 0:
        return '"maxBudgetUsd" must be a number of dollars, more than 0'
    tries = cfg["maxFixTries"]
    if type(tries) is not int or tries < 0:  # not isinstance: True is an int too
        return '"maxFixTries" must be a whole number, 0 or more'
    total = cfg["maxTicketFixes"]
    if type(total) is not int or total < 0:
        return '"maxTicketFixes" must be a whole number, 0 or more'
    wait = cfg["calmWaitMinutes"]
    if type(wait) not in (int, float) or wait < 0:
        return '"calmWaitMinutes" must be a number of minutes, 0 or more'
    for key in ("testWriter", "ticketReview", "calmCheck"):
        if not isinstance(cfg[key], bool):
            return f'"{key}" must be true or false'
    checks = cfg["requiredChecks"]
    if checks is not None and not (
        isinstance(checks, list) and all(isinstance(c, str) and c for c in checks)
    ):
        return '"requiredChecks" must be a list of check names, like ["test"], or null'
    if not (isinstance(cfg["gates"], list) and all(isinstance(g, str) for g in cfg["gates"])):
        return '"gates" must be a list of commands, like ["npm run lint"]'
    copy = cfg["copyFiles"]
    if not (isinstance(copy, list) and all(isinstance(c, str) and c for c in copy)):
        return '"copyFiles" must be a list of paths, like [".env"]'
    if any(Path(c).is_absolute() or ".." in Path(c).parts for c in copy):
        return '"copyFiles" paths must be inside the repo, like [".env"], not absolute or with ..'
    line = cfg["attribution"]
    if line is not None and not (isinstance(line, str) and line.strip() and "\n" not in line):
        return '"attribution" must be one line of text, or null for night-flow\'s own'
    names = cfg["portEnv"]
    if not (
        isinstance(names, list)
        and all(isinstance(x, str) and re.fullmatch(r"[A-Z_][A-Z0-9_]*", x) for x in names)
    ):
        return '"portEnv" must be a list of variable names, like ["PORT"]'
    for key in ("setup", "label"):
        if not isinstance(cfg[key], str) or (key == "label" and not cfg[key]):
            return f'"{key}" must be a string'
    deadline = cfg["deadline"]
    if deadline is not None and not (
        isinstance(deadline, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", deadline)
    ):
        return '"deadline" must be a time like "07:00"'
    return models_error(cfg) or assets_error(cfg["assetsBranch"])


def read_config(path):
    """A config file's settings: {} when it's missing or empty. Exit with one line when it
    isn't a JSON object."""
    try:
        text = path.read_text() if path.exists() else ""
        data = json.loads(text) if text.strip() else {}
    except (OSError, ValueError) as e:  # a folder, not UTF-8, not JSON
        sys.exit(f"night-flow: {path}: can't read it as JSON: {e}")
    if not isinstance(data, dict):
        sys.exit(f'night-flow: {path}: must be a JSON object, like {{"cap": 2}}')
    return data


def repo_dir(home, repo):
    """This repo's folder under ~/.night-flow: its settings and its nights."""
    return home / HOME_DIR / repo.replace("/", "-")


# package.json's runner by lockfile, for its `test` script; npm when there's none
JS_RUNNERS = (
    ("pnpm-lock.yaml", "pnpm test"),
    ("yarn.lock", "yarn test"),
    ("bun.lock", "bun run test"),
    ("bun.lockb", "bun run test"),
)


PY_CONFIGS = ("pyproject.toml", "pytest.ini", "setup.cfg", "setup.py", "tox.ini")


NPM_PLACEHOLDER = "no test specified"  # `npm init`'s test script, which only fails


def test_command(top):
    """The repo's own test command, found from its files, for a PR with no CI and no `gates`:
    (command, the file it came from), or None. Never guessed beyond these (#107)."""
    pkg = top / "package.json"
    if pkg.is_file():
        try:
            scripts = json.loads(pkg.read_text()).get("scripts")
        except (OSError, ValueError, AttributeError):
            scripts = None
        test = scripts.get("test") if isinstance(scripts, dict) else None
        if isinstance(test, str) and test.strip() and NPM_PLACEHOLDER not in test:
            cmd = next((c for f, c in JS_RUNNERS if (top / f).is_file()), "npm test")
            return cmd, "package.json"
    if (top / "Cargo.toml").is_file():
        return "cargo test", "Cargo.toml"
    if (top / "go.mod").is_file():
        return "go test ./...", "go.mod"
    py = next((f for f in PY_CONFIGS if (top / f).is_file()), None)
    if py and any((top / d).is_dir() for d in ("tests", "test")):
        return "python3 -m pytest", py
    make = top / "Makefile"
    if make.is_file() and re.search(r"^test:", make.read_text(errors="ignore"), re.M):
        return "make test", "Makefile"
    return None


def lockfile_setup(top):
    """`setup` from the first lockfile at the repo's root: (command, lockfile), or None.
    Every requirements*.txt there goes into one install."""
    for pattern, cmd in LOCKFILES:
        found = sorted(p.name for p in Path(top).glob(pattern) if p.is_file())
        if found:
            requirements = " ".join(f"-r {name}" for name in found)
            if pattern == "pyproject.toml":
                return pyproject_install(cmd, Path(top)), ", ".join(found)
            return cmd.replace("{requirements}", requirements), ", ".join(found)
    return None


def pyproject_install(cmd, top):
    """`pip install -e .` leaves out a project's dev tools: its `dev` extra when it has one,
    else pytest when pytest runs its tests (#181)."""
    text = (top / "pyproject.toml").read_text(errors="ignore")
    extras = re.search(r"^\[project\.optional-dependencies\]\s*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    if extras and re.search(r"^\s*\"?dev\"?\s*=", extras.group(1), re.M):
        return cmd.replace("-e .", "-e '.[dev]'")
    found = test_command(top)
    if found and "pytest" in found[0]:
        return cmd + " pytest"
    return cmd


RULE_FILES = ("AGENTS.md", "CLAUDE.md")  # where a repo asks agents to sign what they write
THINGS = r"\b(comment|pr|pull request|issue|body|bodies|message)s?\b"
SIGN_RULE = re.compile(  # "end every comment with ...", "a PR body ends with ...", "Attribution:"
    rf"attribution|\b(end|sign|finish)\w*\b[^\n]*{THINGS}[^\n]*\bwith\b"
    rf"|{THINGS}[^\n]*\b(end|sign|finish)\w*\s+with\b",
    re.I,
)


def attribution_rule(top):
    """The attribution line the repo's AGENTS.md or CLAUDE.md asks agents to end what they
    write with: the code span on the line that asks, or the first line of the code block
    right after it. Return (line, file), or None."""
    for name in RULE_FILES:
        path = Path(top) / name
        if not path.is_file():
            continue
        lines = path.read_text(errors="replace").splitlines()
        for i, line in enumerate(lines):
            if not SIGN_RULE.search(line):
                continue
            after_with = re.split(r"\bwith\b", line, flags=re.I)[-1]
            spans = re.findall(r"`([^`]+)`", after_with)
            if spans:
                return spans[-1].strip(), name
            after = [x for x in lines[i + 1 : i + 4] if x.strip()]
            if after and after[0].strip().startswith("```") and len(after) > 1:
                return after[1].strip(), name
    return None


def config_files(top, home, repo=None):
    """The files a night's settings come from, by source, the later winning."""
    files = {"repo": top / REPO_CONFIG, "laptop": home / LAPTOP_CONFIG}
    if repo:
        files["per-repo"] = repo_dir(home, repo) / REPO_SETTINGS
    return files


def load_config(top, home, cap=None, repo=None, ruleset=()):
    """The settings a night runs on, and where each came from: the default, then what
    night-flow finds itself (the checks a ruleset requires, `setup` from the lockfile), then a
    committed .night-flow.json, this laptop's file, this repo's file under ~/.night-flow, and
    `start --cap N`. Exit with one line on a wrong file."""
    files = config_files(top, home, repo)
    found = {}
    if ruleset:
        found["ruleset"] = {"requiredChecks": sorted(ruleset)}
    lock = lockfile_setup(top)
    if lock:
        found[lock[1]] = {"setup": lock[0]}
    rule = attribution_rule(top)
    if rule:
        found.setdefault(rule[1], {})["attribution"] = rule[0]
    layers = {**found, **{name: read_config(path) for name, path in files.items()}}
    extra = sorted(set(layers["laptop"]) - set(LAPTOP_KEYS))
    if extra:
        where = files.get("per-repo", f"~/{HOME_DIR}/<owner>-<repo>/{REPO_SETTINGS}")
        sys.exit(
            f"night-flow: {files['laptop']}: {', '.join(extra)} can't go here; it holds only "
            f"{', '.join(LAPTOP_KEYS)}. The rest goes in {where}"
        )
    for name, path in files.items():  # each file on its own, so the error names the right one
        error = config_error({**DEFAULTS, **layers[name]})
        if error:
            sys.exit(f"night-flow: {path}: {error}")
    layers["flag"] = {} if cap is None else {"cap": cap}  # the value the owner confirmed in prep
    cfg, sources = dict(DEFAULTS), dict.fromkeys(DEFAULTS, "default")
    for name, layer in layers.items():
        known = {k: v for k, v in layer.items() if k in DEFAULTS}  # an unknown key is ignored
        cfg.update(known)
        sources.update(dict.fromkeys(known, name))
    return cfg, sources


def settings_lines(cfg, sources, repo=None):
    """Every setting with its value and source, as `night-flow start` and `config` print them."""
    width = max(map(len, DEFAULTS))
    mine = f"~/{HOME_DIR}/{repo.replace('/', '-') if repo else '<owner>-<repo>'}/{REPO_SETTINGS}"
    return [
        f"settings, each from the last of: default < ruleset or lockfile < repo {REPO_CONFIG} "
        f"< laptop ~/{LAPTOP_CONFIG} < per-repo {mine} < flag --cap",
        *(f"  {k:<{width}}  {json.dumps(cfg[k])}  ({sources[k]})" for k in DEFAULTS),
    ]


def settings_short(cfg, sources):
    """The settings that aren't defaults, in one short line for the board's header, e.g.
    `cap 1 (flag) · requiredChecks check, e2e (ruleset)`; "" when all are defaults."""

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
    if key not in DEFAULTS:
        sys.exit(f"night-flow: unknown setting {key!r}; settings: {', '.join(DEFAULTS)}")
    try:
        value = json.loads(text)
    except ValueError:
        value = text  # a plain word, like a branch name or a command
    data = read_config(path)
    if value is None:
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


def assets_error(branch, default=None):
    """Why `assetsBranch` is wrong, or None. Images never go to the default branch (`default`;
    main and master when it's not known yet) or a branch night-flow makes (#185)."""
    if not (
        isinstance(branch, str)
        and branch
        and not try_run("git", "check-ref-format", f"refs/heads/{branch}").returncode
        and branch not in ("main", "master")
        and not branch.startswith(("night/", "ticket/", "review-fix/"))
    ):
        return '"assetsBranch" must be a branch name of its own, like "night-flow-assets"'
    if branch == default:
        return f'"assetsBranch" must be a branch of its own, not the default branch ({default})'
    return None


def model_for(cfg, kind):
    """The model for one agent run: the role's own, else `model`. A rebase agent is a fix agent;
    each review has its own name, and "review" still sets both."""
    models = cfg["models"]
    if kind == "rebase":
        kind = "fix"
    if kind.endswith("review") and kind not in models:
        kind = "review"
    return models.get(kind, cfg["model"])


def ticket_cfg(cfg, labels):
    """The config for one ticket: its labels override the night's, for this ticket only."""
    out = dict(cfg)
    if MODEL_SONNET in labels:
        out["models"] = {**cfg["models"], "tests": SONNET, "build": SONNET}
    if TESTS_OFF in labels:
        out["testWriter"] = False
    return out


def unknown_labels(cfg, labels):
    """A ticket's night-flow: labels that mean nothing to the script, e.g. a typo."""
    known = {cfg["label"], SOLO, MODEL_SONNET, TESTS_OFF}
    return sorted(x for x in labels if x.startswith("night-flow:") and x not in known)


def night_labels(cfg, labels):
    """The labels on a ticket that are the night's: its label, lanes and night-flow: settings.
    The stop label (night-flow-stopped) isn't one: it stays for the morning."""
    return sorted(x for x in labels if x == cfg["label"] or x.startswith(("lane:", "night-flow:")))


LANE_MARK = "night-flow lane"  # prep's description on each lane:* label it creates


def made_by_night(cfg, name, description):
    """A repo label night-flow made, so the night may delete it: its label, a night-flow:
    setting, or a lane:* label prep created (its description says so). Never a team's own."""
    return (
        name == cfg["label"]
        or name.startswith("night-flow:")
        or (name.startswith("lane:") and (description or "").startswith(LANE_MARK))
    )


def ticket_setup(cfg):
    """What a ticket runs with, for results.json and the report: the test writer's model (None:
    no test writer) and the implementer's."""
    return {
        "tests": model_for(cfg, "tests") if cfg["testWriter"] else None,
        "build": model_for(cfg, "build"),
    }


def setup_text(setup):
    """A ticket_setup() for the report, e.g. "no test writer, build claude-sonnet-5-5"."""
    tests = f"tests {setup['tests']}" if setup["tests"] else "no test writer"
    return f"{tests}, build {setup['build']}"
