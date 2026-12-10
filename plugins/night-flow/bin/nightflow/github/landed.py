"""Whether a write a failed gh call sent went through anyway: looked at before it is sent
again (#454)."""

__all__ = ["went_through", "writes"]

# the gh subcommands that change something on GitHub
WRITES = {"create", "edit", "merge", "comment", "close", "reopen", "rerun", "delete", "ready"}
# the `gh api` flags that make it send something
API_SENDS = {"-f", "-F", "--field", "--raw-field", "--input"}


def writes(args):
    """Whether gh `args` change something on GitHub (a write), not only read it."""
    args = [str(a) for a in args]
    if args[:1] == ["api"]:
        method = flag(args, "-X") or flag(args, "--method")
        return bool(API_SENDS & set(args)) if method is None else method.upper() != "GET"
    return len(args) > 1 and args[1] in WRITES


def flag(args, name):
    """The value after flag `name` in `args`, or None."""
    args = [str(a) for a in args]
    return args[args.index(name) + 1] if name in args[:-1] else None


def went_through(github, args):
    """A look at whether the write gh `args` went through: a function that returns the call's
    output if it did, else None. None when there is no way to look."""
    args = [str(a) for a in args]
    kind, target = tuple(args[:2]), args[2] if len(args) > 2 else None
    head, body, label = flag(args, "--head"), flag(args, "--body"), flag(args, "--add-label")
    if kind == ("pr", "create") and head:
        return lambda: open_pr(github, head)
    if kind == ("pr", "merge") and target:
        return lambda: "" if state(github, "pr", target) == "MERGED" else None
    if kind == ("issue", "comment") and target and body is not None:
        return lambda: "" if commented(github, target, body) else None
    if kind == ("issue", "close") and target:
        return lambda: "" if state(github, "issue", target) == "CLOSED" else None
    if kind[1:] == ("edit",) and target and label and "," not in label:
        return lambda: "" if labelled(github, kind[0], target, label) else None
    return None


def open_pr(github, head):
    """The URL of the open PR from branch `head`, or None."""
    found = github.json(
        "pr", "list", "--head", head, "--state", "open", "--limit", "1", "--json", "url"
    )
    return found[0]["url"] if found else None


def state(github, what, target):
    """The state of PR or issue (`what`) `target`: OPEN, CLOSED or MERGED."""
    return (github.json(what, "view", target, "--json", "state") or {}).get("state")


def commented(github, n, body):
    """Whether issue `n` has a comment `body`."""
    found = github.json("issue", "view", n, "--json", "comments") or {}
    return any(c.get("body", "").strip() == body.strip() for c in found.get("comments", []))


def labelled(github, what, target, label):
    """Whether PR or issue (`what`) `target` has `label`."""
    found = github.json(what, "view", target, "--json", "labels") or {}
    return label in {x.get("name") for x in found.get("labels", [])}
