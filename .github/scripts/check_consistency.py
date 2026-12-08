#!/usr/bin/env python3
"""Fail if night-flow's code and docs disagree with its glossary and its module list.

Run: python3 .github/scripts/check_consistency.py [root]   (default: .)

Three rules, each hit printed as `file:line: rule: text`:
- avoid-word: a word GLOSSARY.md lists under _Avoid_, in the script's code or a skill's files. A
  capitalised word (Shipper) is a name and matches only in its case. Skipped: a word with a
  qualifier, like "agent (when meaning the step)", and the NOISY words below.
- removed-module: a night-flow module or helper that no longer exists, named anywhere in the
  plugin but its CHANGELOG.
- constant-twice: an UPPER_CASE module constant set in two modules, or twice in one.
"""

import ast
import re
import sys
from pathlib import Path

# A glossary entry: **Term**:, its lines, then _Avoid_: a, b
ENTRY = re.compile(r"^\*\*(.+?)\*\*:\n(?:(?!\*\*).*\n)*?_Avoid_:(.*)$", re.M)

# Avoid-words too common in another sense to check: each would flag mostly right uses.
NOISY = {
    "run": "night-flow's own verb, and the glossary's 'agent run'",
    "session": "process sessions (start_new_session) and Claude sessions",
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


def avoid_words(glossary):
    """{avoid word: the glossary's term for it}, for each word that can be checked. A word with
    a qualifier, like "agent (when meaning the step)", is skipped: only a reader can tell
    which sense it is in."""
    words = {}
    for term, avoid in ENTRY.findall(glossary):
        for word in map(str.strip, avoid.split(",")):
            if word and "(" not in word and word.lower() not in NOISY:
                words.setdefault(word, term)
    return words


TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")  # a word, or one part of an identifier
# What may stand between a phrase's words: AgentRun, agent run, agent_run, agent-run.
JOINS = ("", " ", "_", "-")


def tokens(line):
    """The line's words, each with the text between it and the word before."""
    found, end = [], 0
    for m in TOKEN.finditer(line):
        found.append((m.group(), line[end : m.start()]))
        end = m.end()
    return found


def has_phrase(toks, words):
    """Whether `words` appear in `toks` one after another, the last maybe plural. A word the
    glossary capitalises is a name (Shipper), so its case must match; any other word's needn't."""
    n = len(words)
    return any(is_phrase(toks[i : i + n], words) for i in range(len(toks) - n + 1))


def is_phrase(part, words):
    """Whether the tokens `part` are `words`, joined only as one name or phrase."""
    *head, (last, _) = part
    return (
        all(same(t, w) for (t, _), w in zip(head, words))
        and any(same(last, words[-1] + end) for end in ("", "s", "es"))
        and all(gap in JOINS for _, gap in part[1:])
    )


def same(token, word):
    """Whether a line's `token` is the glossary's `word`, in its case if it's capitalised."""
    return token == word if word[0].isupper() else token.lower() == word


def avoid_hits(text, words):
    """(line number, word) for each line of `text` that uses one of the avoid `words`."""
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        toks = tokens(line)
        for word in words:
            if has_phrase(toks, word.split()):
                hits.append((number, word))
    return hits


# night-flow modules and helpers that no longer exist. True: the name is no English word, so any
# mention counts; False: only a module-shaped one (an import, nightflow.x, x.py), since prose
# says "agents" and "errors" all the time.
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
    """A mention of `name` as a module: nightflow.name, nightflow/name, from .name, name.py."""
    if REMOVED[name]:
        return re.compile(rf"\b{name}\b")
    return re.compile(rf"(?:\bnightflow[./]|\bfrom \.+){name}\b|(?<![\w.]){name}\.py\b")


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
            names = [p for a in node.names if ours(a.name) for p in a.name.split(".")]
        else:
            continue
        found += [(node.lineno, n) for n in names]
    return found


def removed_hits(text, python):
    """(line number, name) for each mention of a removed module in `text`, in order."""
    hits = set()
    if python:
        hits |= {(line, name) for line, name in imported(text) if name in REMOVED}
    for number, line in enumerate(text.splitlines(), 1):
        hits |= {(number, name) for name in REMOVED if module_pattern(name).search(line)}
    return sorted(hits)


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
    """(path, line, text) for each constant defined again: in another module of `sources`
    ({path: text}, in order), or twice in one."""
    first, hits = {}, []
    for path, text in sources.items():
        for line, name in constants(text):
            if name in STEP_CONTRACT and "steps/" in path:
                continue
            if name in first:
                hits.append((path, line, f"{name} also at {first[name][0]}:{first[name][1]}"))
            else:
                first[name] = (path, line)
    return hits


PLUGIN = "plugins/night-flow"
TEXT = (".py", ".md", ".json", ".sh", "")  # "": bin/night-flow, a Python file without the ending

# Hits on main that wait on other work: {(path, word or name): the issue that removes them}.
NIGHTFLOW = f"{PLUGIN}/bin/nightflow"
KNOWN = {
    (f"{NIGHTFLOW}/agent_run.py", "Runner"): "#351",
    (f"{NIGHTFLOW}/agent_step.py", "Runner"): "#351",
    (f"{NIGHTFLOW}/agent_step.py", "task"): "#351",
    (f"{NIGHTFLOW}/night.py", "Runner"): "#351",
    (f"{NIGHTFLOW}/night.py", "Shipper"): "#351",
    (f"{NIGHTFLOW}/night_ship.py", "Shipper"): "#351",
    (f"{NIGHTFLOW}/view.py", "HISTORY"): "#351",
}


def files(root, pattern):
    """The files under the plugin matching `pattern`, as (path from `root`, text), in order."""
    for path in sorted(Path(root, PLUGIN).glob(pattern)):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix in TEXT:
            yield path.relative_to(root).as_posix(), path.read_text(errors="ignore")


def hits(root):
    """(path, line, rule, subject, text) for every hit under `root`."""
    words = avoid_words(Path(root, PLUGIN, "GLOSSARY.md").read_text())
    code = dict(files(root, "bin/nightflow/**/*.py"))
    for path, text in [*code.items(), *files(root, "skills/**/*.md")]:
        for line, word in avoid_hits(text, words):
            yield path, line, "avoid-word", word, f"{word} (the glossary says {words[word]})"
    for path, text in files(root, "**/*"):
        if not Path(path).name.startswith("CHANGELOG"):  # a removed name there is history
            python = path.endswith(".py") or path.endswith("/night-flow")
            for line, name in removed_hits(text, python):
                yield path, line, "removed-module", name, name
    for path, line, text in constant_hits(code):
        yield path, line, "constant-twice", text.split()[0], text


def scan(root, known=KNOWN):
    """Each hit under `root` that `known` doesn't list, as `file:line: rule: text`, in order,
    then each `known` entry that no longer hits, so the list only shrinks."""
    found = sorted(hits(root))
    seen = {(h[0], h[3]) for h in found}
    bad = [f"{p}:{line}: {rule}: {text}" for p, line, rule, s, text in found if (p, s) not in known]
    stale = [(p, s, issue) for (p, s), issue in known.items() if (p, s) not in seen]
    return bad + [
        f"{p}: known-hit: {s} no longer hits; remove it ({issue})" for p, s, issue in stale
    ]


if __name__ == "__main__":
    bad = scan(sys.argv[1] if len(sys.argv) > 1 else ".")
    print("\n".join(bad) or "night-flow's words and names agree")
    sys.exit(1 if bad else 0)
