"""The checks before a night (#112): what stops it before any agent runs (a repo without CI
on night PRs among them, #262), and what only warns."""

import collections
import json
import os
import re
import shutil
import sys

from .. import process
from ..core import NIGHT_START, QUEUE_LIMIT, STOP_LABEL, TONIGHT, night_start_tag
from ..settings import ignored_files
from .repo_facts import (
    ACTIONS,
    check_apps,
    ci_workflow_files,
    listed,
    protection_checks,
    ruleset_checks,
)

MIN_GH = (2, 94, 0)  # the issue fields blockedBy, parent, subIssuesSummary in --json came in 2.94.0
PASSED = ("success", "skipped", "neutral")  # a check's conclusion that is no failure


def claude_signed_in(run_cmd=process.run):
    """Whether `claude auth status` says claude -p is signed in."""
    try:
        return bool(json.loads(run_cmd("claude", "auth", "status")).get("loggedIn"))
    except (RuntimeError, ValueError, AttributeError):
        return False


# what failed on the default branch's latest commit, read once (#254, #381): `jobs` the failed
# jobs of its completed runs as (name, conclusion, workflow name), `statuses` its red commit
# statuses and `app_runs` other apps' failed check runs, as (name, conclusion)
DefaultCi = collections.namedtuple("DefaultCi", "jobs statuses app_runs")

RUN_LIMIT = 100  # the default branch's latest runs read: its latest commit's are among them


def read_default_ci(repo, default, github):
    """The DefaultCi of `default`'s latest commit. Raises RuntimeError when GitHub can't be
    read."""
    return DefaultCi(
        failed_jobs(default, github),
        failed_statuses(repo, default, github),
        failed_app_runs(repo, default, github),
    )


def known_failures(ci):
    """The checks failing on the default branch before tonight, from its DefaultCi `ci`, as
    (name, conclusion) pairs: its failed jobs (#254) and its red commit statuses, which no
    Actions job sets (#322, as #298 reads them)."""
    return [(name, conclusion) for name, conclusion, _ in ci.jobs] + ci.statuses


def failed_jobs(default, github):
    """The jobs that failed on the default branch's latest commit with a run, as (name,
    conclusion, workflow name): only its completed runs that didn't pass are opened. A run
    still going on it says nothing yet, and an older commit's red run is no matter: the latest
    commit may have fixed it."""
    runs = github.json(
        "run",
        "list",
        "--branch",
        default,
        "--limit",
        str(RUN_LIMIT),
        "--json",
        "databaseId,headSha,status,conclusion,workflowName",
    )
    runs = runs or []
    failed = []
    for r in runs:
        if r["headSha"] != runs[0]["headSha"] or r.get("status") != "completed":
            continue
        if r.get("conclusion") in PASSED:
            continue
        jobs = (github.json("run", "view", str(r["databaseId"]), "--json", "jobs") or {})["jobs"]
        failed += [
            (j["name"], j.get("conclusion"), r.get("workflowName"))
            for j in jobs
            if j.get("conclusion") not in PASSED
        ]
    return failed


def failed_statuses(repo, default, github):
    """The commit statuses red (failure or error) on the default branch's latest commit."""
    status = github.json("api", f"repos/{repo}/commits/{default}/status?per_page=100") or {}
    return [
        (s["context"], s["state"])
        for s in status.get("statuses") or []
        if s.get("context") and s.get("state") in ("failure", "error")
    ]


def failures_text(default, failed):
    """The lines every night agent gets about the `failed` checks, or "" when none failed."""
    if not failed:
        return ""
    head = f"Checks failing on {default} before tonight, from its latest CI:\n"
    return head + "".join(f"- {name}: {conclusion}\n" for name, conclusion in failed)


def gh_version_problem(text):
    """Why the `gh --version` output `text` is too old for a night, or None."""
    m = re.search(r"gh version (\d+)\.(\d+)\.(\d+)", text or "")
    if not m or tuple(map(int, m.groups())) >= MIN_GH:
        return None
    need = ".".join(map(str, MIN_GH))
    return (
        f"gh {'.'.join(m.groups())} is older than {need}, the oldest night-flow works with. "
        "Update it: `brew upgrade gh` on a Mac, or see https://github.com/cli/cli#installation"
    )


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


BLOCKING = {  # a rule type on the night's branch or tag -> what it blocks
    "creation": "creating it",
    "update": "pushing to it",
    "deletion": None,  # the night never deletes its branch or tag
}


def rule_blocks(rule):
    """What a ruleset rule stops the night doing, or None."""
    kind = rule.get("type")
    if kind == "pull_request":
        if (rule.get("parameters") or {}).get("required_approving_review_count"):
            return "merging without an approving review"
        return None
    return BLOCKING.get(kind)


def ruleset_stops(repo, base, tag, default, github):
    """Lines for each ruleset that would block the night's merges into `base` or its tag
    `tag`, unless the user may always bypass it. One call per ruleset that targets either."""
    out = []
    for r in github.json("api", f"repos/{repo}/rulesets?includes_parents=true") or []:
        if r.get("target") not in ("branch", "tag") or r.get("enforcement") != "active":
            continue
        ref = f"refs/heads/{base}" if r["target"] == "branch" else f"refs/tags/{tag}"
        full = github.json("api", f"repos/{repo}/rulesets/{r['id']}") or {}
        if full.get("current_user_can_bypass") == "always":
            continue
        if not in_ruleset(full.get("conditions"), ref, default):
            continue
        blocks = sorted({b for b in map(rule_blocks, full.get("rules") or []) if b})
        if blocks:
            out.append(
                f'the ruleset "{full.get("name", r["id"])}" on {ref.split("/", 2)[2]} blocks '
                f"{' and '.join(blocks)}; exclude night/** and {NIGHT_START}* from it, or add "
                "yourself to its bypass list"
            )
    return out


PROTECTION_RULES = (
    "query($owner:String!,$name:String!){repository(owner:$owner,name:$name){"
    "branchProtectionRules(first:100){nodes{pattern requiresApprovingReviews "
    "restrictsPushes}}}}"
)


def protection_stops(repo, base, github):
    """Lines for classic branch protection (Settings → Branches) whose pattern matches `base`
    and that asks for a review or limits who may push. A user who can't read the rules: none."""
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
        return []
    data = data if isinstance(data, dict) else {}
    repo_data = (data.get("data") or {}).get("repository") or {}
    rules = (repo_data.get("branchProtectionRules") or {}).get("nodes") or []
    out = []
    for r in rules:
        if not glob_match(r.get("pattern") or "", base):  # `*` stops at a slash (#184)
            continue
        blocks = [
            text
            for key, text in (
                ("requiresApprovingReviews", "merging without an approving review"),
                ("restrictsPushes", "pushing to it"),
            )
            if r.get(key)
        ]
        if blocks:
            out.append(
                f'branch protection "{r["pattern"]}" on {base} blocks {" and ".join(blocks)}; '
                "change it so night/** isn't protected"
            )
    return out


TICKET_BRANCH = "ticket/1-x"  # the shape of a ticket's branch, ticket/<n>-<slug>


def trigger_block(text, event):
    """The `event` trigger (pull_request, push) of a workflow file's text: None when it has
    none, "" when it has no filter, else the lines nested under it."""
    on = re.search(r"^(?:on|\"on\"|'on'|true)\s*:(.*)$", text, re.M)
    if not on:
        return None
    word = rf"\b{event}\b(?!_)"
    inline = on.group(1).split("#")[0].strip()
    if inline:  # on: pull_request, or on: [push, pull_request]
        return "" if re.search(word, inline) else None
    m = re.search(rf"^(\s+){event}\s*(?::(.*))?$", text[on.end() :], re.M)
    if not m:
        m = re.search(rf"^\s*-\s*{event}\s*$", text[on.end() :], re.M)
        return "" if m else None
    if (m.group(2) or "").split("#")[0].strip() not in ("", "{}", "null"):
        return ""
    indent, lines = len(m.group(1)), []
    for line in text[on.end() + m.end() :].splitlines()[1:]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        lines.append(line)
    return "\n".join(lines)


def branch_list(block, key):
    """The patterns under `key` (branches, branches-ignore) in a trigger block, or None."""
    m = re.search(rf"^(\s*){re.escape(key)}\s*:(.*)$", block, re.M)
    if not m:
        return None
    inline = m.group(2).split("#")[0].strip()
    if inline.startswith("["):
        return [x.strip().strip("'\"") for x in inline.strip("[]").split(",") if x.strip()]
    if inline:
        return [inline.strip("'\"")]
    out = []
    for line in block[m.end() :].splitlines()[1:]:
        item = re.match(r"\s*-\s*(.+?)\s*(#.*)?$", line)
        if not item:
            if line.strip():
                break
            continue
        out.append(item.group(1).strip("'\""))
    return out


def trigger_covers(text, event, branch):
    """The `event` trigger of a workflow file's text runs for branch `branch`: the base of a
    pull request, or the branch pushed to."""
    block = trigger_block(text, event)
    if block is None:
        return False
    only, ignore = branch_list(block, "branches"), branch_list(block, "branches-ignore")
    if only is not None:
        hit = [p for p in only if not p.startswith("!") and glob_match(p, branch)]
        return bool(hit) and not any(glob_match(p[1:], branch) for p in only if p.startswith("!"))
    if ignore is not None:
        return not any(glob_match(p, branch) for p in ignore)
    # a push filtered by tags alone runs on no branch
    tags = ("tags", "tags-ignore")
    return event != "push" or all(branch_list(block, k) is None for k in tags)


def runs_on_night_prs(texts, base):
    """Some workflow among `texts` runs on a pull request into `base`."""
    return any(trigger_covers(text, "pull_request", base) for text in texts)


def ci_files(files, base):
    """The names of the workflow `files` ((name, text) pairs) that count as CI on a night
    (#238): their pull_request trigger covers PRs into `base`, or their push trigger covers
    ticket branches, which run on every ticket push."""
    return [
        name
        for name, text in files
        if trigger_covers(text, "pull_request", base) or trigger_covers(text, "push", TICKET_BRANCH)
    ]


def paths_filter(block):
    """The `paths` filter key (paths, paths-ignore) in a trigger block, or None."""
    m = re.search(r"^\s*(paths(?:-ignore)?)\s*:", block or "", re.M)
    return m and m.group(1)


def paths_warnings(files, base):
    """A line for each workflow among `files` ((name, text) pairs) that counts as CI on a night
    only for some paths (#293): every trigger of it that covers the night has a `paths:` or
    `paths-ignore:` filter, so a ticket outside them gets no check."""
    out = []
    for name, text in files:
        covering = [("pull_request", base), ("push", TICKET_BRANCH)]
        keys = [
            paths_filter(trigger_block(text, e)) for e, b in covering if trigger_covers(text, e, b)
        ]
        if keys and all(keys):
            out.append(
                f"{name} runs only for some files (`{keys[0]}:`): a ticket that changes none of "
                "them gets no check and stops after its agents have run"
            )
    return out


def workflow_texts(ref, show):
    """The workflow files on `ref` as (file name, text) pairs, read through `show` (a git
    command's output)."""
    try:
        names = show("git", "ls-tree", "--name-only", ref, ".github/workflows/").split()
    except RuntimeError:
        return []
    return [
        (n.rsplit("/", 1)[-1], show("git", "show", f"{ref}:{n}"))
        for n in names
        if n.endswith((".yml", ".yaml"))
    ]


def assigned_elsewhere(issues, me):
    """Lines for queued issues assigned to someone other than `me`: they don't start (#182)."""
    out = []
    for i in issues:
        others = [a["login"] for a in i.get("assignees") or [] if a.get("login") != me]
        if others:
            out.append(f"#{i['number']} won't start: assigned to {', '.join(others)}")
    return out


def awake_problem(platform=sys.platform, which=shutil.which):
    """Why nothing keeps the machine awake tonight, or None."""
    if platform == "darwin" and which("caffeinate"):
        return None
    return (
        "nothing keeps this machine awake tonight: turn off sleep and suspend yourself"
        if platform != "darwin"
        else "caffeinate isn't on this Mac's PATH: nothing keeps it awake tonight"
    )


GH_SIGNED_OUT = "gh isn't signed in to GitHub: run `gh auth login`"


def short_command_problem(home, shell=None):
    """Why the owner's terminal can't run the short `night-flow` command, with what to do; None
    when it can (#206). Their login shell is asked, since this process's PATH isn't theirs."""
    if not (home / ".local" / "bin" / "night-flow").exists():
        return "the short command `night-flow` isn't installed: run `night-flow setup`"
    shell = shell or os.environ.get("SHELL") or "/bin/sh"
    found = process.try_run(
        "env", "-i", f"HOME={home}", "TERM=dumb", shell, "-lic", "command -v night-flow"
    )
    if found.returncode:
        return (
            "~/.local/bin isn't on your terminal's PATH: add "
            '`export PATH="$HOME/.local/bin:$PATH"` to your shell\'s startup file (~/.zshrc on '
            "a Mac), or start the night with `~/.local/bin/night-flow start`"
        )
    return None


def token_line(environ=os.environ):
    """`night-flow check`'s line on what claude -p signs in with for a long night (#206); None
    with an API key, which warning_lines() names."""
    if environ.get("ANTHROPIC_API_KEY"):
        return None
    if environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return "token: CLAUDE_CODE_OAUTH_TOKEN is set, so a long night stays signed in"
    return (
        "token: claude -p runs on your claude.ai login, which can expire overnight; for a night "
        "of more than a few hours, run `claude setup-token` and export CLAUDE_CODE_OAUTH_TOKEN "
        "in the terminal that runs `night-flow start`"
    )


def stop_lines(repo, base, tag, default, github, run_cmd=None):
    """Why a night of `repo` can't work, one line each, before any agent runs: claude signed
    out, gh too old or signed out (then nothing else is asked of GitHub), a rule that blocks the
    night's merges into `base` or its tag `tag`."""
    out = []
    if not claude_signed_in(run_cmd):
        out.append(
            "claude -p is not signed in. Run `claude auth login`, or for unattended nights "
            "`claude setup-token` and export CLAUDE_CODE_OAUTH_TOKEN"
        )
    try:
        problem = gh_version_problem(github.gh("--version", safe_to_repeat=False))
    except RuntimeError:
        problem = None
    if problem:
        out.append(problem)
    try:
        github.gh("auth", "status", safe_to_repeat=False)
    except RuntimeError:
        return [*out, GH_SIGNED_OUT]
    out += ruleset_stops(repo, base, tag, default, github)
    out += protection_stops(repo, base, github)
    return out


def outside_actions(repo, default, cfg, github):
    """A line for each check `default` requires (its rulesets and branch protection) that no
    GitHub Actions job ran on its latest commit and that isn't in `requiredChecks` (#298): a
    night waits only for Actions checks and those, so its PRs would merge without it. A check
    the latest commit doesn't show, or GitHub that can't be read: no line. The command it gives
    names every check `default` requires that Actions doesn't run, shown or not; the Actions
    ones gate anyway, since the list adds to them (#382)."""
    try:
        required = set(ruleset_checks(repo, default, github))
        required |= set(protection_checks(repo, default, github))
        apps = check_apps(repo, default, github) if required else {}
    except RuntimeError:
        return []
    have = list(cfg["requiredChecks"] or [])
    outside = sorted(c for c in required if c in apps and apps[c] != ACTIONS and c not in have)
    every = have + sorted(c for c in required if c not in have and apps.get(c) != ACTIONS)
    command = f"night-flow config set requiredChecks '{json.dumps(every)}'"
    return [
        f'{default} requires the check "{c}", which GitHub Actions doesn\'t run, so a night PR '
        f"would merge without waiting for it: add it with `{command}`"
        for c in outside
    ]


def red_gate_stops(default, cfg, workflows, ci):
    """A line for each gating check red on `default` (#381), from its DefaultCi `ci`: a failed
    job of its latest commit in a workflow that runs on night PRs (`workflows`, their names;
    None: any workflow), or another app's check run or a commit status named in
    `requiredChecks`. The CI wait holds every ticket's merge on it, and no fix on a ticket's
    branch is for it, so each ticket would run and then stop. A cancelled run says nothing
    about the code, and GitHub that couldn't be read (`ci` None): no line."""
    if ci is None:
        return []
    named = cfg["requiredChecks"] or []
    failed = [(n, c) for n, c, w in ci.jobs if workflows is None or w in workflows]
    failed += [(n, c) for n, c in ci.statuses + ci.app_runs if n in named]
    return [
        f'"{name}" is red ({conclusion}) on {default}\'s latest commit, and it gates every '
        f"night PR, so no ticket can merge while it's red: make it pass on {default} first"
        for name, conclusion in failed
        if conclusion != "cancelled"
    ]


def failed_app_runs(repo, default, github):
    """The check runs of apps other than Actions (CircleCI, Jenkins) that failed on the
    default branch's latest commit, as (name, conclusion) pairs."""
    runs = listed(f"repos/{repo}/commits/{default}/check-runs?", "check_runs", github)
    return [
        (r["name"], r.get("conclusion"))
        for r in runs
        if (r.get("app") or {}).get("slug") != ACTIONS
        and r.get("status") == "completed"
        and r.get("conclusion") not in PASSED
    ]


NIGHT_BRANCHES = "night/**"  # the pattern that covers every night branch
ADD_WORKFLOW = "add a workflow that runs on pull requests (`on: pull_request`)"
NO_WORKFLOW = f"no CI in this repo (no GitHub Actions workflow): {ADD_WORKFLOW}"


def no_ci_stop(workflows, cfg, why=NO_WORKFLOW):
    """The night's stop for a repo with no CI on night PRs, `why` and what to change (#222),
    or None when it has CI: night-flow merges only what CI checked, and runs no tests here
    instead (#262)."""
    if workflows or cfg["requiredChecks"]:
        return None
    return f"{why}; night-flow merges only what CI checked"


def filter_fix(name, text, base):
    """What to change in workflow file `name` (its `text`) so its pull_request trigger, whose
    branch filter leaves out `base`, runs on PRs into it (#291); None without that trigger."""
    block = trigger_block(text, "pull_request")
    if block is None:
        return None
    under = "under pull_request"
    only = branch_list(block, "branches")
    if only is None:
        hit = [p for p in branch_list(block, "branches-ignore") or [] if glob_match(p, base)]
        return f"in {name}, remove {quoted(hit)} from `branches-ignore:` {under}" if hit else None
    out = []
    if not any(glob_match(p, base) for p in only if not p.startswith("!")):
        out.append(f"add {quoted([NIGHT_BRANCHES])} to `branches:` {under}")
    hit = [p for p in only if p.startswith("!") and glob_match(p[1:], base)]
    if hit:
        out.append(f"remove {quoted(hit)} from `branches:` {under}")
    return f"in {name}, {' and '.join(out)}"


def quoted(patterns):
    """Branch `patterns` as a workflow file writes them: 'night/**', 'n*'."""
    return ", ".join(f"'{p}'" for p in patterns)


def night_pr_ci(workflows, files, base, default):
    """(workflows that count, their file names, why there is no CI and what to change): a
    repo whose workflow `files` on `default` all skip pull requests into `base` and pushes to
    ticket branches has no CI on night PRs, like a repo with none (#222, #238). A workflow whose
    pull_request branch filter leaves out `base` is named, with the edit (#291). Workflows that
    can't be read count, with no names."""
    names = ci_files(files, base)
    if files and not names:
        fixes = [f for f in (filter_fix(n, text, base) for n, text in files) if f]
        why = (
            f"no CI on night PRs (no workflow on {default} runs on pull requests into "
            "night/** or on pushes to ticket/**)"
        )
        return 0, [], f"{why}: {'; '.join(fixes) or ADD_WORKFLOW}"
    return workflows, names, NO_WORKFLOW


# `known`: what fails on the default branch before tonight (known_failures), None when GitHub
# couldn't be read: the night records it without reading it again
Preflight = collections.namedtuple(
    "Preflight", "stops warnings workflows machine ci_names known", defaults=(None,)
)


# what the preflight checks: the `repo` and its night of `day`, starting from its `default`
# branch with the settings `cfg` and the merge `methods`; `top`, the checkout's folder; `home`,
# the owner's home folder
PreflightOf = collections.namedtuple("PreflightOf", "repo day default cfg methods top home")


def run_preflight(of, github, run_cmd=None):
    """The one check before a night (#112, #205) of `of` (a PreflightOf): `night-flow check`
    prints it, and `night-flow start` prints it and exits on any stop. Return Preflight: the
    stops and the warnings, one line each, the repo's CI workflow count, and `check`'s lines
    for the machine checks that passed (#206). With no stop it creates the night's label and
    the stop label, so prep can add them to tickets."""
    repo, day, default, cfg, methods, top, home = of
    base = f"night/{day}"
    stops = stop_lines(repo, base, night_start_tag(day), default, github, run_cmd)
    if GH_SIGNED_OUT in stops:  # every check below asks GitHub
        return Preflight(stops, [], 0, [], [])
    process.try_run("git", "fetch", "origin")  # the default branch and the earlier night branches
    listed = ci_workflow_files(repo, github)
    workflows = len(listed)
    files = workflow_texts(f"origin/{default}", run_cmd) if workflows else []
    workflows, ci_names, why = night_pr_ci(workflows, files, base, default)
    stop = no_ci_stop(workflows, cfg, why)
    stops += [stop] if stop else []
    ci = [listed.get(n) for n in ci_names]
    default_ci = read_default_ci_or_none(repo, default, github)
    stops += red_gate_stops(default, cfg, ci if ci and all(ci) else None, default_ci)
    warnings = warning_lines(run_cmd) + paths_warnings(files, base)
    warnings += outside_actions(repo, default, cfg, github)
    warnings += unmerged_nights(default, base, github, run_cmd)
    if methods[0] != "rebase":
        warnings.append(f"rebase merging is off in this repo: night PRs merge with {methods[0]}")
    warnings += ignored_files(top, home, repo)
    queue = github.json(
        "issue",
        "list",
        "--state",
        "open",
        "--label",
        TONIGHT,
        "--json",
        "number,assignees",
        "--limit",
        str(QUEUE_LIMIT),
    )
    if any(i.get("assignees") for i in queue or []):
        warnings += assigned_elsewhere(queue, github.gh("api", "user", "--jq", ".login"))
    machine = ["gh: signed in"]
    short = short_command_problem(home)
    if short:
        warnings.append(short)
    else:
        machine.insert(0, "short command: `night-flow` runs in your terminal")
    if ci_names:
        machine.append(f"CI: {', '.join(ci_names)}")
    elif workflows:
        machine.append(f"CI: {workflows} GitHub Actions workflow{'s' if workflows > 1 else ''}")
    machine += filter(None, [token_line()])
    if not stops:
        night_labels(github)
    known = known_failures(default_ci) if default_ci else None
    return Preflight(stops, warnings, workflows, machine, ci_names, known)


def read_default_ci_or_none(repo, default, github):
    """read_default_ci, or None when GitHub can't be read: a stop never comes from a GitHub
    error (#381)."""
    try:
        return read_default_ci(repo, default, github)
    except RuntimeError:
        return None


def night_labels(github):
    """Create (or update) the stop label and the night's label, before prep or the night
    adds them to tickets."""
    github.gh(
        "label",
        "create",
        STOP_LABEL,
        "--color",
        "d93f0b",
        "--force",
        "--description",
        "night-flow stopped on this ticket; see its comment",
    )
    github.gh(
        "label",
        "create",
        TONIGHT,
        "--color",
        "0e8a16",
        "--force",
        "--description",
        "checked by /night-flow:prep; night-flow builds it tonight",
    )


def warning_lines(run_cmd, platform=sys.platform, which=shutil.which):
    """What might hurt the night, one line each; it still runs."""
    out = []
    if os.environ.get("ANTHROPIC_API_KEY"):
        out.append("ANTHROPIC_API_KEY is set; claude -p will bill the API, not your subscription")
    problem = awake_problem(platform, which)
    if problem:
        out.append(problem)
    out += filter(None, [laptop_problem(platform, run_cmd)])
    return out


# advice for the owner, not a problem: the report lists no gap for it (#227)
LAPTOP = "a laptop: keep the lid open and the charger in (a closed lid sleeps it all night)"


def laptop_problem(platform, run_cmd):
    """A Mac with a battery (`pmset -g batt`): caffeinate can't stop a closed lid's sleep, and
    a night cut off by it doesn't continue on its own (#185)."""
    if platform != "darwin":
        return None
    try:
        batt = run_cmd("pmset", "-g", "batt")
    except RuntimeError:
        return None
    if "InternalBattery" not in batt:
        return None
    return LAPTOP


def night_prs(default, github):
    """The PRs from night branches into `default`: {branch: [{state, url}]}, one gh call."""
    prs = github.json(
        "pr",
        "list",
        "--state",
        "all",
        "--base",
        default,
        "--json",
        "headRefName,state,url",
        "--limit",
        "200",
    )
    out = {}
    for p in prs or []:
        if p.get("headRefName", "").startswith("night/"):
            out.setdefault(p["headRefName"], []).append(p)
    return out


def branch_state(branch, default, prs, run_cmd):
    """Where the night branch `branch` stands against `default`: {merged, pr}. Merged: its
    PR merged, or the default branch already holds its commits (nothing merged into it, or a
    merge without a PR). `pr`: its open PR's URL, else its merged one's, else None."""
    mine = prs.get(branch, [])
    merged = any(p["state"] == "MERGED" for p in mine)
    if not merged:
        try:
            run_cmd("git", "merge-base", "--is-ancestor", f"origin/{branch}", f"origin/{default}")
            merged = True
        except RuntimeError:
            merged = False
    url = next((p["url"] for p in mine if p["state"] == "OPEN"), None)
    url = url or next((p["url"] for p in mine if p["state"] == "MERGED"), None)
    return {"branch": branch, "default": default, "merged": merged, "pr": url}


def branch_line(s):
    """One line on whether a night branch is on the default branch yet (#120)."""
    if s["merged"]:
        return f"{s['branch']} is on {s['default']}" + (f" ({s['pr']})" if s["pr"] else "")
    return f"{s['branch']} isn't on {s['default']} yet: " + (
        f"merge its PR {s['pr']}" if s["pr"] else "no PR yet; /night-flow:morning opens one"
    )


def unmerged_nights(default, current, github, run_cmd):
    """A line for each earlier night branch on GitHub that isn't on `default` yet. Without a
    readable origin, none: it's a warning, never a reason not to start."""
    try:
        heads = run_cmd("git", "ls-remote", "--heads", "origin", "night/*")
    except RuntimeError:
        return []
    names = sorted(set(re.findall(r"refs/heads/(night/\S+)", heads)) - {current})
    if not names:
        return []
    prs = night_prs(default, github)
    states = (branch_state(b, default, prs, run_cmd) for b in names)
    return [branch_line(s) for s in states if not s["merged"]]
