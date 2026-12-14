"""Short text for the terminal, comments and the report: cut to length, durations, names and
numbers."""

import re


def clip(text, limit=300):
    """The end of `text` in at most `limit` characters, cut at a word or line boundary and
    marked with "…" (#196); one word longer than that is cut where it must be."""
    if len(text) <= limit:
        return text
    cut = text[len(text) - limit + 1 :]
    if not text[-len(cut) - 1].isspace():
        space = re.search(r"\s", cut)
        if space:
            cut = cut[space.end() :]
    return "…" + cut.lstrip()


def names(checks):
    """The `checks`' names, as one line: "test, lint"."""
    return ", ".join(c["name"] for c in checks)


def run_ids(checks):
    """The Actions run ids in the `checks`' links, sorted, each once."""
    return sorted({m for c in checks for m in re.findall(r"/runs/(\d+)", c["link"])})


def elapsed(seconds):
    """How long, for the terminal: "40 s", "9 min", "1 h 5 min"."""
    s = int(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    return f"{s // 3600} h {s % 3600 // 60} min"


def who(key):
    """A view key or agent's ticket as the terminal names it: "#3", "night", "queue"."""
    return f"#{key}" if isinstance(key, int) else key


STEP_NAMES = {"tests": "test", "build": "code"}  # run names the owner would misread (#425)


def step_name(ticket, kind):
    """An agent's step as the board, night.log and the report name it, from its run name `kind`:
    "code agent" (run "build", never "build": it reads as compiling, #425), "test agent",
    "ticket review agent", "CI fix agent". A run from an older version says just "review"."""
    if kind == "review":
        kind = "night-review" if ticket == "night" else "ticket-review"
    kind = STEP_NAMES.get(kind, kind)
    return re.sub(r"^ci\b", "CI", kind.replace("-", " ")) + " agent"


def whose(ticket, kind):
    """A ticket's agent for a line: "#3 code agent", and "night review agent" (not "night night
    review agent") for the night's."""
    name = step_name(ticket, kind)
    return name if name.startswith(f"{who(ticket)} ") else f"{who(ticket)} {name}"


def usd(x):
    """A run's cost in dollars; anything that isn't a number counts as 0."""
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def pr_number(url):
    return url.rstrip("/").rsplit("/", 1)[-1]


def pr_repo(url):
    """The owner/name of the repo a PR's URL (https://github.com/owner/name/pull/7) is in."""
    return "/".join(url.split("/")[3:5])


def cut(text, n=160):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def stopped_once(reason):
    """`reason` after a line that already says "stopped:", without a "stopped: " of its own:
    "Review stopped: the terminal closed", not "stopped: stopped: ..." (#504)."""
    return reason[len("stopped: ") :] if reason.startswith("stopped: ") else reason
