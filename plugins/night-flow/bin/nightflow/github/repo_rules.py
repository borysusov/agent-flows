"""The repo's rules (rulesets, classic branch protection) read for the preflight: the ones
that block a night, and the ones that only slow it or stop some tickets."""

import collections
import re

from ..core import NIGHT_START

TICKET_BRANCH = "ticket/1-x"  # the shape of a ticket's branch, ticket/<n>-<slug>
REVIEW_FIX_BRANCH = "review-fix/2026-01-01-000000"  # a review fix's, review-fix/<date>-<time>

# the preflight's lines from the repo's rules: `stops` keep the night from starting,
# `warnings` don't
RuleLines = collections.namedtuple("RuleLines", "stops warnings")

STOP, WARN = "stop", "warn"
NIGHT_FIX = f"exclude night/** and {NIGHT_START}* from it, or add yourself to its bypass list"
OWN_FIX = "exclude ticket/** and review-fix/** from it, or add yourself to its bypass list"
OWN_REFS = "ticket/** and review-fix/**"
UP_TO_DATE = (
    "requires branches to be up to date before merging: each merge leaves the night's other "
    "open PRs behind, so each rebases and waits for CI again; the night still runs, slower. "
    'To merge faster, turn off "Require branches to be up to date before merging"'
)
FORCE_PUSH = (
    "force-pushing them: a ticket that rebases after its first push stops there, the others merge"
)
# a rule type on a ref the night writes -> what it blocks: the night branch and the start tag,
# which the night creates once and the night branch then changes only through PRs
REF_RULES = {"creation": "creating it", "update": "pushing to it"}
# on the night's own ticket/ and review-fix/ branches, which it creates and pushes with the
# agents' unsigned commits (#472); it force-pushes them after a rebase, which only warns
OWN_RULES = {
    "creation": "creating them",
    "update": "pushing to them",
    "required_signatures": "pushing the agents' unsigned commits",
}
UNREADABLE = re.compile(r"HTTP 40[34]|Not Found|Resource not accessible", re.I)


def glob_match(pattern, name):
    """A GitHub ref pattern (fnmatch style; `*` stops at a slash, `**` doesn't) matches `name`."""
    rx = re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*")
    return re.fullmatch(rx.replace(r"\?", "[^/]"), name) is not None


def in_ruleset(conditions, ref, default):
    """A ruleset's `ref_name` conditions include the full ref `ref`. `~DEFAULT_BRANCH` is
    `default`, `~ALL` every ref."""
    names = (conditions or {}).get("ref_name") or {}

    def hit(patterns):
        for p in patterns or []:
            if p == "~ALL" or (p == "~DEFAULT_BRANCH" and ref == f"refs/heads/{default}"):
                return True
            if glob_match(p, ref):
                return True
        return False

    return hit(names.get("include")) and not hit(names.get("exclude"))


def night_branch_rule(rule, methods):
    """(STOP or WARN, what it does) for a ruleset `rule` on the night branch, merged into by
    `methods[0]`, or None. GitHub signs only a squash merge: a rebase merge can't be signed,
    and a merge commit brings the agents' unsigned commits."""
    kind, params = rule.get("type"), rule.get("parameters") or {}
    if kind == "pull_request" and params.get("required_approving_review_count"):
        return STOP, "merging without an approving review"
    if kind == "required_signatures" and methods[0] != "squash":
        return (
            STOP,
            f"{methods[0]} merging its PRs' unsigned commits (only a squash merge is signed)",
        )
    if kind == "required_status_checks" and params.get("strict_required_status_checks_policy"):
        return WARN, UP_TO_DATE
    what = REF_RULES.get(rule.get("type"))
    return (STOP, what) if what else None


def own_branch_rule(rule):
    """(STOP or WARN, what it does) for a ruleset `rule` on a ticket or review-fix branch, or
    None."""
    if rule.get("type") == "non_fast_forward":
        return WARN, FORCE_PUSH
    what = OWN_RULES.get(rule.get("type"))
    return (STOP, what) if what else None


def tag_rule(rule):
    """(STOP, what it does) for a ruleset `rule` on the night's start tag, or None."""
    what = REF_RULES.get(rule.get("type"))
    return (STOP, what) if what else None


def soft_json(github, path):
    """`gh api path` as JSON; None when the user may not read it (403, 404)."""
    try:
        return github.json("api", path)
    except RuntimeError as e:
        if UNREADABLE.search(str(e)):
            return None
        raise


def rule_lines(repo, base, tag, default, methods, github):
    """RuleLines of the active rulesets that bind what the night writes: its branch `base`
    (merged into by `methods[0]`), its start tag `tag`, its ticket and review-fix branches.
    A ruleset the user may always bypass or is exempt from, or one GitHub won't show: none.
    One call per ruleset that targets a branch or a tag."""
    out = RuleLines([], [])
    for r in soft_json(github, f"repos/{repo}/rulesets?includes_parents=true") or []:
        if r.get("target") not in ("branch", "tag") or r.get("enforcement") != "active":
            continue
        full = soft_json(github, f"repos/{repo}/rulesets/{r['id']}") or {}
        if full.get("current_user_can_bypass") in ("always", "exempt"):
            continue
        name = f'the ruleset "{full.get("name", r["id"])}"'
        for label, found, fix in ruleset_refs(full, r["target"], base, tag, default, methods):
            add_lines(out, f"{name} on {label}", found, fix)
    return out


def ruleset_refs(full, target, base, tag, default, methods):
    """(the refs' name in a line, what the ruleset `full` does to them, what to change) for
    each kind of ref the night writes that `full` binds. Ticket and review-fix branches it binds
    alike share one line."""
    rules = full.get("rules") or []

    def of(ref, judge):
        if not in_ruleset(full.get("conditions"), ref, default):
            return []
        return [x for x in map(judge, rules) if x]

    if target == "tag":
        return [(tag, of(f"refs/tags/{tag}", tag_rule), NIGHT_FIX)]
    night = of(f"refs/heads/{base}", lambda x: night_branch_rule(x, methods))
    ticket = of(f"refs/heads/{TICKET_BRANCH}", own_branch_rule)
    fix = of(f"refs/heads/{REVIEW_FIX_BRANCH}", own_branch_rule)
    own = [(OWN_REFS, ticket, OWN_FIX)] if ticket == fix else []
    own = own or [("ticket/**", ticket, OWN_FIX), ("review-fix/**", fix, OWN_FIX)]
    return [(base, night, NIGHT_FIX), *own]


def add_lines(out, who, found, fix):
    """Add to RuleLines `out` the lines for what `who` (a rule on some refs) does: one stop line
    for all it blocks, a warning line for each thing it only slows."""
    stops = sorted({what for kind, what in found if kind == STOP})
    if stops:
        out.stops.append(f"{who} blocks {' and '.join(stops)}; {fix}")
    for kind, what in found:
        if kind == WARN and what == UP_TO_DATE:
            out.warnings.append(f"{who} {UP_TO_DATE}")
        elif kind == WARN:
            out.warnings.append(f"{who} blocks {what}; {fix}")


PROTECTION_RULES = (
    "query($owner:String!,$name:String!){repository(owner:$owner,name:$name){"
    "branchProtectionRules(first:100){nodes{pattern requiresApprovingReviews "
    "restrictsPushes requiresStrictStatusChecks}}}}"
)


def protection_lines(repo, base, github):
    """RuleLines of classic branch protection (Settings → Branches) whose pattern matches
    `base`, read in one call: a stop for a rule that asks for a review or limits who may push,
    a warning for one that asks for up-to-date branches (#471). A user who can't read the rules:
    none."""
    owner, name = repo.split("/")
    try:
        data = github.json(
            "api",
            "graphql",
            "-f",
            f"query={PROTECTION_RULES}",
            "-F",
            f"owner={owner}",
            "-F",
            f"name={name}",
        )
    except RuntimeError:
        return RuleLines([], [])
    data = data if isinstance(data, dict) else {}
    repo_data = (data.get("data") or {}).get("repository") or {}
    rules = (repo_data.get("branchProtectionRules") or {}).get("nodes") or []
    out = RuleLines([], [])
    for r in rules:
        if not glob_match(r.get("pattern") or "", base):  # `*` stops at a slash (#184)
            continue
        who = f'branch protection "{r["pattern"]}" on {base}'
        found = [
            (STOP, text)
            for key, text in (
                ("requiresApprovingReviews", "merging without an approving review"),
                ("restrictsPushes", "pushing to it"),
            )
            if r.get(key)
        ]
        found += [(WARN, UP_TO_DATE)] if r.get("requiresStrictStatusChecks") else []
        add_lines(out, who, found, "change it so night/** isn't protected")
    return out
