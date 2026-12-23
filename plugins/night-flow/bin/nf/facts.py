"""The fact list a ticket review reads: from git alone, which files the ticket's test agent
committed, and the commits (with their reasons) that changed each since. The review judges each
change (ADR 0003)."""

FACT_LIST = "fact-list.md"


def fact_list(repo, wt, n, written):
    """Ticket `n`'s fact list: the files its test agent committed (`written`, a range, or "") and
    what changed them since."""
    lines = []
    for path in repo.changed(wt, written) if written else []:
        since = f"{written.split('..')[-1]}..HEAD"
        out = repo.git("log", "-z", "--format=%h %B", since, "--", path, cwd=wt)
        made = [" ".join(c.split()) for c in out.split("\0") if c.strip()]
        lines.append(f"- `{path}`" + (", changed since by:" if made else ": unchanged since"))
        lines += [f"  - {c}" for c in made]
    listed = "\n".join(lines or ["- none"])
    return f"# Fact list for #{n}\n\n## The test agent's files\n\n{listed}\n"
