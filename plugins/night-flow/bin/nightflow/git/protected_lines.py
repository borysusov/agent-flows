"""The protected lines: the test writer's lines no other agent may change, which of them an
agent changed since a commit, and where they stand after the test writer fixed them."""

import difflib

from .git_reads import changed_files, git_diff, lines_at
from .timeouts import highest_timeout, inserted_timeout, timeout_raised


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
    """A block without its blank first and last lines: a reflow of blank lines changes no test.
    An all-blank block is empty."""
    kept = [i for i, line in enumerate(block) if line.strip()]
    return block[kept[0] : kept[-1] + 1] if kept else []


def intact(lines, blocks, python=False):
    """Each block is still in `lines`, unchanged and in order: lines added around or between
    them don't matter, nor a test's timeout added or raised (#506). `python`: the file is
    Python, where only pytest's timeout marker counts."""
    return found_at(lines, blocks, python) is not None


def found_at(lines, blocks, python=False):
    """The indices in `lines` of each line of `blocks`, found in order, each unchanged or with
    a test's timeout added or raised, else None."""
    at, out = 0, []
    for block in blocks:
        tries = (kept_from(lines, i, block, python) for i in range(at, len(lines)))
        found = next((f for f in tries if f is not None), None)
        if found is None:
            return None
        out += found
        at = found[-1] + 1
    return out


def kept_from(lines, i, block, python):
    """The indices of `block`'s lines when it starts at `lines[i]`, else None: each line
    unchanged or with a test's timeout added or raised, and between them only lines that add a
    timeout to the test below no lower than the block's own (#506)."""
    top, b, out = highest_timeout(block, python), 0, []
    while b < len(block):
        if i >= len(lines):
            return None
        if timeout_raised(block[b], lines, i, python):
            out.append(i)
            b += 1
        elif not out or inserted_timeout(lines, i, python) < top:
            return None
        i += 1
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
        py = name.endswith(".py")
        guarded = {i for b in protected.get(name, []) for i in found_at(old, [list(b)], py) or []}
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


def missing(wt, ref, protected, elsewhere=()):
    """The files whose protected blocks aren't all at commit `ref`, unchanged: each block in its
    own file in order, or (a test moved unchanged, #135) every block found in one of the
    `elsewhere` files."""
    texts = {}

    def lines(name):  # a file missing at `ref` has no lines, so no block is intact in it
        if name not in texts:
            texts[name] = lines_at(wt, ref, name)
        return texts[name]

    out = []
    for name, kept in protected.items():
        blocks = [list(b) for b in kept]
        if intact(lines(name), blocks, name.endswith(".py")):
            continue
        if all(any(intact(lines(f), [b], f.endswith(".py")) for f in elsewhere) for b in blocks):
            continue
        out.append(name)
    return out


def broken(wt, since, protected):
    """The one protected-lines rule, for every step: the files whose test writer's lines
    (`protected`, {file: [block]}) were intact at `since` and aren't at HEAD; the caller words
    the problem. A test moved unchanged to another file is intact; every other line, in those
    files too, any agent may change (#101, #134, #135)."""
    if not protected:
        return []
    elsewhere = changed_files(wt, since)
    was = set(missing(wt, since, protected, elsewhere))
    return [f for f in missing(wt, "HEAD", protected, elsewhere) if f not in was]


def protected_md(protected):
    """.night-flow/protected-tests.md: the test writer's lines no other agent may change."""
    lines = [
        "# The test writer's lines",
        "",
        "Another agent wrote these acceptance tests. The script stops the ticket if any of",
        "these lines is changed or removed. One change is allowed: adding or raising a test's",
        "own timeout (`}, 10000)` closing its `it`/`test`/`describe`/hook call, `{ timeout:",
        "10000 }` right after its name, or `@pytest.mark.timeout(N)` above it), never to 0,",
        "with the test's body unchanged. Every other line, in these files too, is yours to",
        "change where the ticket asks for it.",
    ]
    for name, blocks in protected.items():
        lines += ["", f"## {name}", ""]
        for block in blocks:
            lines += ["````", *block, "````"]
    return "\n".join(lines) + "\n"
