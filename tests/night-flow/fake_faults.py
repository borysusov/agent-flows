"""GitHub's failures for the tests: what `gh` prints when GitHub fails, and the rules a test
switches on so a FakeWorld fails that way (see FakeWorld.fail)."""

import dataclasses

# -- what gh prints (stderr, exit 1) ---------------------------------------------------
# a GraphQL error that comes and goes, even on plain reads and edits (#447)
SOMETHING_WENT_WRONG = (
    "GraphQL: Something went wrong while executing your query. This may be the result of a "
    "timeout, or it could be a GitHub bug. Please include `C0DE:1A2B:3C4D5E:6F7A8B:9C0D1E2F` "
    "when reporting this issue."
)
# a 5xx: REST calls name the status; GraphQL calls print the body gh got
BAD_GATEWAY = "HTTP 502: Bad Gateway (https://api.github.com/repos/o/app/issues/1)"
GRAPHQL_BAD_GATEWAY = 'non-200 OK status code: 502 Bad Gateway body: "<html>502</html>"'
# the network itself: a call that waited and gave up
TIMED_OUT = (
    'Post "https://api.github.com/graphql": net/http: request canceled '
    "(Client.Timeout exceeded while awaiting headers)"
)
# a secondary rate limit: no reset in `gh api rate_limit`; GitHub's Retry-After says when
SECONDARY_LIMIT = (
    "HTTP 403: You have exceeded a secondary rate limit. Please wait a few minutes before you "
    "try again. If you reach out to GitHub Support for help, please include the request ID "
    "C0DE:1A2B:3C4D5E. (https://api.github.com/graphql)"
)
# a label edit GitHub refuses
LABEL_FAILED = "failed to update https://github.com/o/app/issues/1: could not add label"
# gh's own refusal before it merges (pr merge's blockedReason, gh 2.103), by merge state
BLOCKED_REASONS = {
    "BLOCKED": "the base branch policy prohibits the merge",
    "BEHIND": "the head branch is not up to date with the base branch",
    "DIRTY": "the merge commit cannot be cleanly created",
}


def not_mergeable(repo, n, why):
    """What `gh pr merge` prints, exit 1, for PR `n` it won't merge for `why`."""
    admin = (
        ""
        if why == BLOCKED_REASONS["DIRTY"]
        else "\nTo use administrator privileges to immediately merge the pull request, add the "
        "`--admin` flag."
    )
    return (
        f"X Pull request {repo}#{n} is not mergeable: {why}.\n"
        "To have the pull request merged after all the requirements have been met, add the "
        "`--auto` flag." + admin
    )


# the merge mutation's refusals, in the race after a look said CLEAN:
# a merge refused because the branch must be up to date with its base (strict checks, #471)
OUT_OF_DATE = (
    "GraphQL: Head branch is out of date. Review and try the merge again. (mergePullRequest)"
)
# a merge GitHub refuses because the PR conflicts with its base
NOT_MERGEABLE = "GraphQL: Pull Request is not mergeable (mergePullRequest)"
# a merge a ruleset refuses, whatever the checks say
RULESET = (
    "GraphQL: Repository rule violations found\n\nCommits must have verified signatures.\n\n"
    " (mergePullRequest)"
)
# a head that moved between the look and the merge
HEAD_MODIFIED = (
    "GraphQL: Head branch was modified. Review and try the merge again. (mergePullRequest)"
)


def unresolved_issue(n):
    """What gh prints for issue `n`, deleted or moved to another repo."""
    return (
        f"GraphQL: Could not resolve to an issue or pull request with the number of {n}. "
        "(repository.issue)"
    )


def unresolved_pr(n):
    """What gh prints for PR `n` that GitHub doesn't show yet (or has no such PR)."""
    return (
        f"GraphQL: Could not resolve to a PullRequest with the number of {n}. "
        "(repository.pullRequest)"
    )


# a fork: gh's default repo is upstream, which has none of origin's branches
def no_head(base, head):
    """What `gh pr create` prints when the repo has no branch `head`."""
    return (
        "pull request create failed: GraphQL: Head sha can't be blank, Base sha can't be blank, "
        f"No commits between {base} and {head}, Head ref must be a branch (createPullRequest)"
    )


HANG = "hang"  # an error that is no text: the call never answers until the world lets it go
# no text either: the call holds until the night's stop kills it (stop_calls), then exits as
# Ctrl+C does; with `lands`, GitHub did it first (#504)
STOPPED = "stopped"


# the commands that change something on GitHub; every other one only reads
WRITES = (
    "issue edit",
    "issue comment",
    "issue close",
    "label create",
    "label delete",
    "pr create",
    "pr edit",
    "pr close",
    "pr merge",
    "run rerun",
)


def is_write(args):
    """Whether the gh command `args` changes something on GitHub."""
    return " ".join(map(str, args[:2])) in WRITES


@dataclasses.dataclass
class Fault:
    """One failure mode: each gh call that `match`es fails with `error`. `match`: "read",
    "write", "any", the start of the command line ("pr merge", "issue edit 2 --add-label"),
    or a function of its args. It skips the first `skip` matching calls, then fails `times`
    of them (None: every one after), or, with `seconds`, every one until that much clock time
    has passed since its first failure (a Retry-After). `lands`: the write happens on GitHub
    and gh still fails (#454)."""

    match: object
    error: str
    times: object = 1
    skip: int = 0
    lands: bool = False
    seconds: object = None
    seen: int = 0  # matching calls so far
    failed: int = 0  # of those, failed
    since: object = None  # the clock at its first failure

    def matches(self, args):
        if callable(self.match):
            return self.match(args)
        if self.match == "any":
            return True
        if self.match in ("read", "write"):
            return is_write(args) == (self.match == "write")
        return " ".join(map(str, args)).startswith(self.match)

    def hits(self, args, now):
        """Whether this call (`args`, at clock `now`) fails by this rule; counts it."""
        if not self.matches(args):
            return False
        self.seen += 1
        if self.seen <= self.skip:
            return False
        if self.seconds is not None:
            self.since = now if self.since is None else self.since
            return now - self.since < self.seconds
        if self.times is not None and self.failed >= self.times:
            return False
        self.failed += 1
        return True
