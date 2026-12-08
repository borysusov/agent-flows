#!/usr/bin/env python3
"""Fail if night-flow's code and docs disagree with its glossary and its module list.

Run: python3 .github/scripts/check_consistency.py [root]   (default: .)

Three rules, each one function below, each hit printed as `file:line: rule: text`:
- avoid-word: a word GLOSSARY.md lists under _Avoid_, in the script's code or a skill's files,
  in any case and as any part of an identifier (RunnerOf, self.runner, RUNNER_CAP). Forms
  covered: the word itself, +s/es/ies, +ed/d, +ing, +ion (validated, staging, categories).
  Skipped: a word with a qualifier, like "agent (when meaning the step)", and the NOISY words.
- removed-module: a night-flow module or helper that no longer exists, named anywhere in the
  plugin but its CHANGELOG. A name that is also an English word (agents, errors, shipping)
  counts only as a module: an import, nightflow.x, nightflow/x, from .x, x.py. So prose like
  "the shipping module" is not found: the trade-off for not flagging every "agents".
- constant-twice: an UPPER_CASE module constant set in two modules, or twice in one.

One script, not three like check_limit.py: the rules share the file walk and the KNOWN list.
"""

import ast
import re
import sys
from pathlib import Path

PLUGIN = "plugins/night-flow"
NIGHTFLOW = f"{PLUGIN}/bin/nightflow"

# Hits on main that wait on other work: {(path, word or name): (how many lines hit, issue)}.
# More hits than that fail (a new one came in); fewer fail too, so the count only goes down.
KNOWN = {
    (f"{NIGHTFLOW}/agent_run.py", "Runner"): (6, "#351"),
    (f"{NIGHTFLOW}/agent_step.py", "Runner"): (2, "#351"),
    (f"{NIGHTFLOW}/board.py", "Runner"): (4, "#351"),
    (f"{NIGHTFLOW}/flow.py", "Runner"): (16, "#351"),
    (f"{NIGHTFLOW}/flow.py", "Shipper"): (13, "#351"),
    (f"{NIGHTFLOW}/night.py", "Runner"): (9, "#351"),
    (f"{NIGHTFLOW}/night.py", "Shipper"): (5, "#351"),
    (f"{NIGHTFLOW}/night_queue.py", "Runner"): (9, "#351"),
    (f"{NIGHTFLOW}/night_ship.py", "Shipper"): (1, "#351"),
    (f"{NIGHTFLOW}/process.py", "Runner"): (1, "#351"),
    (f"{NIGHTFLOW}/view.py", "HISTORY"): (1, "#351"),
}


# -- avoid-word ------------------------------------------------------------------------------

# A glossary entry: **Term**:, its lines, then _Avoid_: a, b
ENTRY = re.compile(r"^\*\*(.+?)\*\*:\n(?:(?!\*\*).*\n)*?_Avoid_:(.*)$", re.M)

# Avoid-words too common in another sense to check: each would flag mostly right uses.
NOISY = {
    "run": "night-flow's own verb, and the glossary's 'agent run'",
    "session": "process sessions (start_new_session) and Claude sessions",
    "task": "everyday English ('your task'); a ticket is named by its own word",
    "job": "GitHub Actions jobs, and a step's job (the glossary's own word)",
    "track": "git tracks files",
    "chain": "shell commands chained, and files shared in a chain",
    "workflow": "GitHub Actions workflows",
    "context": "GitHub check contexts and Python context managers",
    "target": "a thread's target, a ruleset's target, the install TARGET",
    "result": "claude -p's 'result' field and results.json",
    "output": "a command's output and claude's --output-format",
    "response": "an API's response",
    "failure": "test and CI failures (known_failures)",
    "abort": "git rebase --abort",
    "block": "a diff's blocks and the 'blocked' status",
    "bug": "bugs in the code a ticket builds",
    "type": "JSON schema types and Python types",
    "finding": "a review's findings (the glossary means a follow-up only)",
    "role": "follow-ups.json's 'role' field, kept so older nights still read",
    "category": "the morning's risk and change categories, not a stop's kind",
    "payload": "HTTP payloads in the code a night builds",
}

TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")  # a word, or one part of an identifier
# What may stand between a phrase's words: AgentRun, agent run, agent_run, agent-run.
JOINS = ("", " ", "_", "-")


def avoid_words(glossary):
    """{avoid word: the glossary's term for it}, for each word that can be checked."""
    words = {}
    for term, avoid in ENTRY.findall(glossary):
        for word in map(str.strip, avoid.split(",")):
            if word and "(" not in word and word.lower() not in NOISY:
                words.setdefault(word, term)
    return words


def forms(word):
    """The forms of `word` (lower case) the check looks for: plural, past, -ing, -ion."""
    found = {word, word + "s", word + "es", word + "ed", word + "ing", word + "ion"}
    if word.endswith("e"):  # stage: staged, staging; validate: validation
        found |= {word + "d", word[:-1] + "ing", word[:-1] + "ion"}
    if word.endswith("y"):  # category: categories
        found.add(word[:-1] + "ies")
    return found


def tokens(line):
    """The line's words, lower case, each with the text between it and the word before."""
    found, end = [], 0
    for m in TOKEN.finditer(line):
        found.append((m.group().lower(), line[end : m.start()]))
        end = m.end()
    return found


def is_phrase(part, words):
    """Whether the tokens `part` are `words` (lower case), joined only as one name or phrase."""
    *head, (last, _) = part
    return (
        all(token == word for (token, _), word in zip(head, words))
        and last in forms(words[-1])
        and all(gap in JOINS for _, gap in part[1:])
    )


def has_phrase(toks, words):
    """Whether `words` appear in the line's `toks` one after another."""
    n = len(words)
    return any(is_phrase(toks[i : i + n], words) for i in range(len(toks) - n + 1))


def avoid_hits(text, words):
    """(line number, word) for each line of `text` that uses one of the avoid `words`."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        toks = tokens(line)
        found += [(number, w) for w in words if has_phrase(toks, w.lower().split())]
    return found


def avoid_word_rule(root):
    """Avoid-word hits in the script's code and the skills' files."""
    words = avoid_words(Path(root, PLUGIN, "GLOSSARY.md").read_text())
    for path, text in [*files(root, "bin/nightflow/**/*.py"), *files(root, "skills/**/*.md")]:
        for line, word in avoid_hits(text, words):
            yield path, line, "avoid-word", word, f"{word} (the glossary says {words[word]})"


# -- removed-module --------------------------------------------------------------------------

# night-flow modules and helpers that no longer exist. True: the name is no English word, so any
# mention counts; False: only a module-shaped one, since prose says "agents" all the time.
REMOVED = {
    "shipping": False,
    "nightfiles": True,
    "night_folders": True,
    "errors": False,
    "agents": False,
    "night_agents": True,
    "patch_all": True,
}


def module_pattern(name):
    """A mention of `name` as a module: nightflow.name, nightflow/name, from .name, name.py,
    or an import from nightflow that names it (in Markdown code too)."""
    if REMOVED[name]:
        return re.compile(rf"\b{name}\b")
    return re.compile(
        rf"(?:\bnightflow[./]|\bfrom \.+){name}\b|(?<![\w.]){name}\.py\b"
        rf"|\bfrom (?:\.+|nightflow\b)[\w.]* import [\w ,(]*\b{name}\b"
    )


def ours(module):
    """Whether `module` is night-flow's own package or one of its modules."""
    return module == "nightflow" or (module or "").startswith("nightflow.")


def imported(text):
    """(line number, name) for each name a night-flow import in `text` brings in: a relative
    one, or one from the nightflow package."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.level or ours(node.module)):
            names = (node.module or "").split(".") + [a.name for a in node.names]
        elif isinstance(node, ast.Import):
            names = [part for a in node.names if ours(a.name) for part in a.name.split(".")]
        else:
            continue
        found += [(node.lineno, n) for n in names]
    return found


def removed_hits(text, python):
    """(line number, name) for each mention of a removed module in `text`, in order."""
    found = set()
    if python:
        found |= {(line, name) for line, name in imported(text) if name in REMOVED}
    for number, line in enumerate(text.splitlines(), 1):
        found |= {(number, name) for name in REMOVED if module_pattern(name).search(line)}
    return sorted(found)


def removed_module_rule(root):
    """Removed-module hits anywhere in the plugin but its CHANGELOG (a removed name there is
    history)."""
    for path, text in files(root, "**/*"):
        if not Path(path).name.startswith("CHANGELOG"):
            python = path.endswith((".py", "/night-flow"))  # bin/night-flow: Python, no ending
            for line, name in removed_hits(text, python):
                yield path, line, "removed-module", name, name


# -- constant-twice --------------------------------------------------------------------------

# What every step module declares, by design (steps/__init__.py): its own value of each.
STEP_CONTRACT = {"NAME", "RUN", "KIND", "SCHEMA", "DONE"}


def constants(text):
    """(line number, name) for each UPPER_CASE name the module's top level assigns."""
    found = []
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            names = target.elts if isinstance(target, ast.Tuple) else [target]
            found += [
                (node.lineno, n.id) for n in names if isinstance(n, ast.Name) and n.id.isupper()
            ]
    return found


def constant_hits(sources):
    """(path, line, name, first path, first line) for each constant defined again: in another
    module of `sources` ({path: text}, in order), or twice in one."""
    first, found = {}, []
    for path, text in sources.items():
        for line, name in constants(text):
            if name in STEP_CONTRACT and "steps/" in path:
                continue
            if name in first:
                found.append((path, line, name, *first[name]))
            else:
                first[name] = (path, line)
    return found


def constant_rule(root):
    """Constant-twice hits in the script's code."""
    for path, line, name, at, at_line in constant_hits(dict(files(root, "bin/nightflow/**/*.py"))):
        yield path, line, "constant-twice", name, f"{name} also at {at}:{at_line}"


# -- the walk and KNOWN ----------------------------------------------------------------------

TEXT = (".py", ".md", ".json", ".sh", "")  # "": bin/night-flow, a Python file without the ending
RULES = (avoid_word_rule, removed_module_rule, constant_rule)


def files(root, pattern):
    """The files under the plugin matching `pattern`, as (path from `root`, text), in order."""
    for path in sorted(Path(root, PLUGIN).glob(pattern)):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix in TEXT:
            yield path.relative_to(root).as_posix(), path.read_text(errors="ignore")


def scan(root, known=KNOWN):
    """Each hit under `root` that `known` doesn't cover, as `file:line: rule: text`, in order,
    then each `known` entry whose count is off. A known file with more hits than its count
    shows all of them, so the new one can be found."""
    found = sorted(h for rule in RULES for h in rule(root))
    counts = {}
    for path, _, _, subject, _ in found:
        counts[path, subject] = counts.get((path, subject), 0) + 1
    over = {k for k, (count, _) in known.items() if counts.get(k, 0) > count}
    lines = [
        f"{path}:{line}: {rule}: {text}"
        for path, line, rule, subject, text in found
        if (path, subject) not in known or (path, subject) in over
    ]
    return lines + [
        f"{path}: known-hit: {subject} hits {counts.get((path, subject), 0)} times,"
        f" KNOWN says {count} ({issue})"
        for (path, subject), (count, issue) in sorted(known.items())
        if counts.get((path, subject), 0) != count
    ]


if __name__ == "__main__":
    bad = scan(sys.argv[1] if len(sys.argv) > 1 else ".")
    print("\n".join(bad) or "night-flow's words and names agree")
    sys.exit(1 if bad else 0)
