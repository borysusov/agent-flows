#!/usr/bin/env python3
"""Fail if night-flow's code and docs disagree with its glossary and its module list.

Run: python3 .github/scripts/check_consistency.py [root]   (default: .)

Three rules, each one function below, each hit printed as `file:line: rule: text`:
- avoid-word: a word GLOSSARY.md lists under _Avoid_, in the script's code or a skill's files,
  in any case and as any part of an identifier (RunnerOf, self.runner, RUNNER_CAP). Forms
  covered: the word itself, +s/es/ies, +ed/d, +ing, +ion (validated, staging, categories).
  Skipped: a word with a qualifier, like "agent (when meaning the step)", and the NOISY words.
- removed-module: a module named anywhere in the plugin or in its tests (tests/night-flow) that
  bin/nf doesn't have: an import, nf.x, nf/x or, in the script itself, from .x. Any mention of
  nightflow, the package of the code before 0.13.0, is one too.
- constant-twice: an UPPER_CASE module constant set in two modules, or twice in one.

One script, not three like check_limit.py: the rules share the file walk and the KNOWN list.
"""

import ast
import re
import sys
from pathlib import Path

PLUGIN = "plugins/night-flow"
TESTS = "tests/night-flow"
CODE = "bin/nf/**/*.py"  # the script, under PLUGIN

# Hits on main that wait on other work: {(path, word or name): (how many lines hit, issue)}.
# More hits than that fail (a new one came in); fewer fail too, so the count only goes down.
KNOWN = {}


# -- avoid-word ------------------------------------------------------------------------------

# A glossary entry: **Term**:, its lines, then _Avoid_: a, b
ENTRY = re.compile(r"^\*\*(.+?)\*\*:\n(?:(?!\*\*).*\n)*?_Avoid_:(.*)$", re.M)

# Avoid-words too common in another sense to check: each would flag mostly right uses.
NOISY = {
    "run": "night-flow's own verb, and the glossary's 'agent run'",
    "session": "process sessions (start_new_session) and Claude sessions",
    "task": "everyday English ('your task'); a ticket is named by its own word",
    "job": "GitHub Actions jobs, and a step's job (the glossary's own word)",
    "workflow": "GitHub Actions workflows",
    "context": "GitHub check contexts and Python context managers",
    "target": "a thread's target, a ruleset's target, an API's target",
    "result": "claude -p's 'result' field",
    "output": "a command's output and claude's --output-format",
    "response": "an API's response",
    "failure": "test and CI failures",
    "abort": "git rebase --abort",
    "block": "a diff's blocks and the 'blocked' status",
    "bug": "bugs in the code a ticket builds",
    "finding": "a review's findings (the glossary means a follow-up only)",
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
    for path, text in [*files(root, CODE), *files(root, "skills/**/*.md")]:
        for line, word in avoid_hits(text, words):
            yield path, line, "avoid-word", word, f"{word} (the glossary says {words[word]})"


# -- removed-module --------------------------------------------------------------------------

GONE = "nightflow"  # the package before 0.13.0: any mention of it counts
# a module of nf that text names: nf.x, nf/x, or an import from nf (in Markdown code too)
NAMED = re.compile(rf"\b({GONE})\b|\bnf[./]([a-z]\w*)")
FROM_NF = re.compile(r"\bfrom nf import ([\w, ]+)")


def imported(text):
    """(line, module) for each module of nf that Python `text` imports; none when it doesn't
    parse, which the text check still reads."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            whole = ".".join(filter(None, ["nf" if node.level else "", node.module]))
            names = [f"nf.{a.name}" for a in node.names] if whole == "nf" else [whole]
        else:
            continue
        yield from ((node.lineno, n.split(".")[1]) for n in names if n.startswith("nf."))


def removed_hits(text, modules, python):
    """(line, name) of each module `text` names that isn't one of `modules`."""
    found = set(imported(text)) if python else set()
    for number, line in enumerate(text.splitlines(), 1):
        found |= {(number, m.group(1) or m.group(2)) for m in NAMED.finditer(line)}
        names = [n for m in FROM_NF.finditer(line) for n in m.group(1).split(",")]
        found |= {(number, n.split()[0]) for n in names if n.strip()}
    return sorted((line, name) for line, name in found if name not in modules)


def removed_module_rule(root):
    """Removed-module hits anywhere in the plugin, and in its tests."""
    modules = {Path(path).stem for path, _ in files(root, CODE)}
    for path, text in [*files(root, "**/*"), *files(root, "**/*", TESTS)]:
        python = path.endswith((".py", "/night-flow"))  # bin/night-flow: Python, no ending
        for line, name in removed_hits(text, modules, python):
            yield path, line, "removed-module", name, name


# -- constant-twice --------------------------------------------------------------------------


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
            if name in first:
                found.append((path, line, name, *first[name]))
            else:
                first[name] = (path, line)
    return found


def constant_rule(root):
    """Constant-twice hits in the script's code."""
    for path, line, name, at, at_line in constant_hits(dict(files(root, CODE))):
        yield path, line, "constant-twice", name, f"{name} also at {at}:{at_line}"


# -- the walk and KNOWN ----------------------------------------------------------------------

TEXT = (".py", ".md", ".json", ".sh", "")  # "": bin/night-flow, a Python file without the ending
RULES = (avoid_word_rule, removed_module_rule, constant_rule)


def files(root, pattern, folder=PLUGIN):
    """The files under `folder` (the plugin) matching `pattern`, as (path from `root`, text),
    in order."""
    for path in sorted(Path(root, folder).glob(pattern)):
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
