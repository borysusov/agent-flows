"""The test guard: which files hold tests, and which of them, or of the test writer's lines,
an agent changed since a commit; and where those lines stand after the test writer fixed them."""

import difflib
import re

from . import process


class DiffFailed(RuntimeError):
    """A `git diff` the test guard reads failed: without it the guard can't tell which lines
    to protect, so its ticket stops (#368)."""


def git_diff(wt, *args):
    """`git diff args` in `wt`, its output as is: process.run strips it, and a guarded last
    line's trailing spaces count. Throw DiffFailed if it fails: an empty diff would turn the
    guard off quietly (#368)."""
    cmd = ("git", "diff", *args)
    r = process.try_run(*cmd, cwd=wt)
    if r.returncode:
        raise DiffFailed(f"{' '.join(cmd)} failed: {(r.stderr or r.stdout).strip()[-500:]}")
    return r.stdout


def added_lines(wt, since, until="HEAD"):
    """The test writer's own lines: what the commits `since..until` added, as {file: [block]},
    a block being the lines one diff hunk added, in file order. Blank-only blocks are left out:
    they guard nothing. The script, not an agent, protects exactly these lines (#101)."""
    out = {}
    for name in changed_files(wt, since, until):
        diff = git_diff(wt, "-U0", "--no-color", "--no-renames", f"{since}..{until}", "--", name)
        blocks, block = [], None
        for line in diff.splitlines():
            if line.startswith("@@"):
                block = []
                blocks.append(block)
            elif block is not None and line.startswith("+"):  # not the "+++ b/name" header
                block.append(line[1:])
        blocks = [trim(b) for b in blocks if any(x.strip() for x in b)]
        if blocks:
            out[name] = blocks
    return out


def trim(block):
    """A block without its blank first and last lines: a reflow of blank lines changes no test."""
    while not block[0].strip():
        block = block[1:]
    while not block[-1].strip():
        block = block[:-1]
    return block


def intact(lines, blocks):
    """Each block is still in `lines`, unchanged and in order: lines added around or between
    them don't matter."""
    return found_at(lines, blocks) is not None


def found_at(lines, blocks):
    """The indices in `lines` of each line of `blocks`, found unchanged and in order, else
    None."""
    at, out = 0, []
    for block in blocks:
        n = len(block)
        at = next((i for i in range(at, len(lines) - n + 1) if lines[i : i + n] == block), -1)
        if at < 0:
            return None
        out += range(at, at + n)
        at += n
    return out


def after_fix(wt, before, protected):
    """The test writer's lines once it fixed its tests in the commits `before..HEAD` (#373): in
    each file those commits changed, its lines from `protected` ({file: [block]}) where the fix
    left them, together with every line the fix wrote, as blocks; in the other files, the blocks
    as they were."""
    out = {name: [list(b) for b in blocks] for name, blocks in protected.items()}
    for name in changed_files(wt, before):
        old, new = lines_at(wt, before, name), lines_at(wt, "HEAD", name)
        # each block on its own: one the fix removed leaves the others guarded
        guarded = {i for b in protected.get(name, []) for i in found_at(old, [list(b)]) or []}
        marked = set()
        for op, i1, _, j1, j2 in difflib.SequenceMatcher(None, old, new, False).get_opcodes():
            if op == "equal":
                marked.update(j for j in range(j1, j2) if i1 + j - j1 in guarded)
            else:  # the fix's own lines
                marked.update(range(j1, j2))
        blocks = [trim(b) for b in runs(new, marked) if any(x.strip() for x in b)]
        out.pop(name, None)
        if blocks:
            out[name] = blocks
    return out


def lines_at(wt, ref, name):
    """File `name`'s lines at commit `ref`, or none where it doesn't exist."""
    r = process.try_run("git", "show", f"{ref}:{name}", cwd=wt)
    return [] if r.returncode else r.stdout.splitlines()


def runs(lines, marked):
    """The runs of consecutive `lines` whose indices are in `marked`, as blocks."""
    blocks, last = [], None
    for i in sorted(marked):
        if last is None or i != last + 1:
            blocks.append([])
        blocks[-1].append(lines[i])
        last = i
    return blocks


def merge_protected(*protected):
    """Several tickets' protected lines as one {file: [block]}."""
    out = {}
    for p in protected:
        for name, blocks in (p or {}).items():
            out.setdefault(name, []).extend(blocks)
    return out


# a file that holds tests or the support they share (a conftest, a test tool's config, a
# fixture, mock, golden-file or snapshot folder), by its path: the one rule is_test() reads
# (#101, #321, #386)
TEST_PATH = re.compile(
    r"(^|/)(tests?|specs?|__tests__|e2e|cypress|fixtures|__fixtures__|__mocks__"
    r"|testdata|__snapshots__)/"
    r"|[._-](test|spec)\.\w+$|(^|/)test_[^/]*$|(^|/)(conftest|tests)\.py$|\.snap$"
    r"|(^|/)(playwright|vitest|jest|cypress)\.config\.\w+$",
    re.I,
)


WORKFLOWS = ".github/workflows/"  # the repo's CI, which no fix step may change


def is_test(path):
    """A file that holds tests or their support, by its path: the one test-path rule, for the
    report, the test writer's verify (its fixed test too) and the fix steps' (#101, #321)."""
    return bool(TEST_PATH.search(path))


def changed_files(wt, since, until="HEAD"):
    """The files the commits `since..until` added, changed or deleted, a rename as both."""
    try:
        names = process.run(
            "git", "diff", "--name-only", "--no-renames", f"{since}..{until}", cwd=wt
        )
    except RuntimeError as e:  # the guard reads this list too
        raise DiffFailed(str(e)) from e
    return [f for f in names.splitlines() if f]


def held(wt, ref, name):
    """File `name` exists at commit `ref`."""
    return process.try_run("git", "cat-file", "-e", f"{ref}:{name}", cwd=wt).returncode == 0


def edited_tests(wt, since, until="HEAD", tests=()):
    """The files that held tests at `since` and that the commits `since..until` changed or
    deleted: by their path, or named in `tests`. A new test file is not in it: adding a test
    changes none."""
    rows = process.run("git", "diff", "--name-status", "--no-renames", f"{since}..{until}", cwd=wt)
    return [
        name
        for status, _, name in (r.partition("\t") for r in rows.splitlines())
        if status in ("M", "D") and (name in tests or is_test(name))
    ]


def missing(wt, ref, protected, elsewhere=()):
    """The files whose protected blocks aren't all at commit `ref`, unchanged: each block in its
    own file in order, or (a test moved unchanged, #135) every block found in one of the
    `elsewhere` files."""
    texts = {}

    def lines(name):
        if name not in texts:
            r = process.try_run("git", "show", f"{ref}:{name}", cwd=wt)
            texts[name] = None if r.returncode else r.stdout.splitlines()
        return texts[name]

    out = []
    for name, kept in protected.items():
        blocks = [list(b) for b in kept]
        own = lines(name)
        if own is not None and intact(own, blocks):
            continue
        if all(any(intact(lines(f) or [], [b]) for f in elsewhere) for b in blocks):
            continue
        out.append(name)
    return out


def broken(wt, since, protected):
    """The one test-guard rule, for every step: the test writer's lines (`protected`, {file:
    [block]}) that were intact at `since` and aren't at HEAD, as one phrase naming their files,
    or "". A test moved unchanged to another file is intact; every other line, in those files
    too, any agent may change (#101, #134, #135)."""
    if not protected:
        return ""
    elsewhere = changed_files(wt, since)
    was = set(missing(wt, since, protected, elsewhere))
    files = [f for f in missing(wt, "HEAD", protected, elsewhere) if f not in was]
    if not files:
        return ""
    return f"{', '.join(files)} (lines the test writer wrote were changed or removed)"


def protected_md(protected):
    """.night-flow/protected-tests.md: the test writer's lines no other agent may change."""
    lines = [
        "# The test writer's lines",
        "",
        "Another agent wrote these acceptance tests. The script stops the ticket if any of",
        "these lines is changed or removed. Every other line, in these files too, is yours",
        "to change where the ticket asks for it.",
    ]
    for name, blocks in protected.items():
        lines += ["", f"## {name}", ""]
        for block in blocks:
            lines += ["````", *block, "````"]
    return "\n".join(lines) + "\n"
