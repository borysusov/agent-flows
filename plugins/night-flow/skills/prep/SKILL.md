---
name: prep
description: Evening gate for a night-flow night - check that the repo can run one, read the spec and tickets, ask the owner about what's open on one screen, and label tonight's set. Use when the owner says "prep the night" or runs /night-flow:prep.
disable-model-invocation: true
---

Prepare tonight's night-flow run for the repo in the current directory, together with the owner. The night builds only the tickets you label here, one at a time, each from the night branch as the last one left it. Nobody will answer its agents' questions, so everything open gets settled now.

**You change GitHub issues and `~/.night-flow`, never the repo**: no file, commit, push or PR. A repo change the night needs is the owner's, landed the way the repo's rules say.

**One screen.** Steps 1 to 3 only look (but for the short command). Step 4 puts everything on one screen, once. Only an answer that opens a new question gets another.

## 1. Can this repo run a night?

The night won't start while one of the first four is wrong. Tell the owner each problem in one line, with its fix.

- **Tools.** `gh --version` is 2.94 or later, `claude --version` 2.1.280 or later (else `claude update`); `gh auth status` and `claude auth status` say signed in. Run `night-flow setup`: it installs the short command, or updates it.
- **Repo.** `gh repo view --json nameWithOwner,defaultBranchRef` and `git remote get-url origin` name the same repo (in a fork they may not).
- **Default branch.** No check failed on its latest commit: `gh api 'repos/{owner}/{repo}/commits/<default>/check-runs?per_page=100' --jq '.check_runs[] | "\(.name): \(.conclusion)"'`, and `gh api 'repos/{owner}/{repo}/commits/<default>/status' --jq '.statuses[] | "\(.context): \(.state)"'`.
- **Labels.** The repo has `night-flow:tonight` and `night-flow:stopped`: `gh label list --search night-flow --limit 200 --json name`. Create a missing one with `gh label create <name>` in step 5; leave one that exists as it is.
- **CI on the night's PRs.** Nothing merges without a check, and only you read the workflows. Read each file `git ls-tree -r --name-only origin/<default> .github/workflows` lists, with `git show origin/<default>:<file>` (after a `git fetch`). A ticket's PR goes from `ticket/<n>` into `night/<date>`; the night PR, a draft, from there into the default branch. A workflow covers a ticket's PR with `on: pull_request` whose `branches`, `branches-ignore` and `types` let that PR through, or with `on: push` that lets `ticket/<n>` through. A `paths` filter leaves a ticket that touches none of those paths with no check, which stops it. An `if:` that is false on the PR covers nothing either: on the job, or one it `needs`, the check is skipped; on the test step, it is green with nothing tested.
  - A workflow that tests code but skips either PR (`branches: [main]`, `if: github.base_ref == 'main'`, `if: "!github.event.pull_request.draft"`): show the owner the one-line edit, such as `branches: [main, 'night/**']`, or an `if:` that lets both through.
  - The night's opening also pushes the tag `night-start-<date>`. A workflow that runs on it (`on: create`, or `on: push` with a `tags` that matches, or with neither `branches` nor `tags`) and releases or deploys: show the owner the edit that keeps this tag out, such as `tags: ['v*']` beside the `branches` it needs.
  - No workflow at all, yet the default branch shows checks: another app runs CI. Ask whether it runs on PRs into `night/**`.
  - No CI: show one short workflow with the repo's own commands (with no tests yet, ones that pass without them, as step 3 says), such as

    ```yaml
    on: pull_request
    jobs:
      test:
        runs-on: ubuntu-latest
        steps:
          - uses: actions/checkout@v4
          - run: <install command> && <test command>
    ```

  When nothing covers the night's PRs, **prep ends here**: once the owner's change is on the default branch, prep runs again.
- **Rules.** Rulesets on branches: `gh api 'repos/{owner}/{repo}/rules/branches/night/x'`, and the same for `ticket/1`. Classic branch protection, and rulesets on tags:

  ```bash
  gh api graphql -F owner='{owner}' -F name='{repo}' -f query='query($owner:String!,$name:String!){repository(owner:$owner,name:$name){viewerPermission branchProtectionRules(first:100){nodes{pattern requiresApprovingReviews requiredApprovingReviewCount requiresCommitSignatures requiredStatusCheckContexts restrictsPushes blocksCreations lockBranch allowsForcePushes}} rulesets(first:100,includeParents:true,targets:[TAG]){nodes{name enforcement conditions{refName{include exclude}} rules(first:50){nodes{type}}}}}}'
  ```

  A classic rule counts when its `pattern` matches `night/x` or `ticket/1` (`*` stops at a slash). Tell the owner about a rule that would stop tickets: an approval, signed commits, a required check that doesn't run on these PRs, a limit on who pushes, a ban on creating these branches or force-pushing `ticket/*`; on `ticket/1`, also a required PR or any required check: the script pushes there directly. An `ACTIVE` tag ruleset with `CREATION` that covers `refs/tags/night-start-x` stops the night as it opens.

  Unless `viewerPermission` is `ADMIN`, GitHub hides classic rules behind an empty list: say you couldn't check them, and that an admin can, under Settings → Branches.
- **Last night.** `night-flow report` prints it (it exits 1 when there was none). If its first line says it was cut off and `--resume` continues it, ask the owner whether to do that instead: then prep ends here.

## 2. Settings and tickets

**Settings.** `night-flow config` prints the five settings. They are kept outside the repo.

- **`setup`** is the shell command run at the root of each fresh worktree before its agents. Nothing guesses it: unset, they start with nothing installed. When it is unset, find every lockfile and dependency file with `git ls-files`, and propose one command that installs them all, each in its folder: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && (cd web && npm ci)`. It leaves git clean (a frozen install, into ignored folders). A Python project at the root goes into `.venv` there, which the agents get on their PATH. With nothing to install, say nothing.
- **`envFiles`** are the git-ignored files copied into each worktree, none by default. List the candidates with `git ls-files --others --ignored --exclude-standard -- ':(glob)**/.env*'`. Name each and what it points at, since it may hold real secrets or reach real data, and ask only whether the tests need it. A test may read another ignored file, such as a local config: the same question.

**Tickets.** The candidates are the open issues labelled `ready-for-agent`, or with none, the open issues the owner picks: `gh issue list --label ready-for-agent --state open --limit 500 --json number,title,body,labels,assignees`. Raise `--limit` while the list is exactly that long.

- Read each with `gh issue view <n> --json comments,parent,blockedBy,subIssuesSummary`, then its spec (the parent issue, or the one its `## Parent` line names), AGENTS.md / CLAUDE.md, the ADRs, and enough code to know which files it touches.
- A spec never runs: an issue with sub-issues or the label `spec`.
- An issue that an open night PR closes is built, and stays open until the owner merges that PR: leave it out, and with it each ticket that builds on it. Find them with `gh pr list --state open --limit 200 --json number,headRefName,body --jq '.[] | select(.headRefName | startswith("night/"))'`.
- One labelled `night-flow:stopped` has the reason in a comment on its draft PR or on the issue. The question or gap it names goes on the screen. Labelled again, it starts from scratch, but not while its `ticket/<n>` branch on origin ends in a commit night-flow didn't make on this computer, or comes from a night that was cut off: then the owner deletes the branch first.

## 3. Check every ticket

**Night agents** work only inside their worktree (tracked files and `envFiles`). They have no GitHub access: no push, no `gh`, no CI log. One that changes `.github/workflows/` stops its ticket. Check each criterion, and each option you offer, against this.

A ticket passes when all of these hold. Note each that doesn't, with the fix you recommend.

- **Small**: one behaviour, fits one agent's context. Else split it.
- **Testable**: each acceptance criterion is one a test can check, through an interface the ticket names, or one marked by hand (its text says "by hand" or "manual"): the owner checks it in the morning. A ticket with only by-hand criteria gets no tests, so look first for a part a test can check.
- **Settled**: no decision left open, and no contradiction with its spec, its comments (a triage brief), other tickets, existing tests, the code, or the repo's agent notes (AGENTS.md / CLAUDE.md) and docs.
- **Within reach** of a night agent.
- **Reversible**: no architecture change or new ADR, no hard-to-revert migration, no break of a public API. Else leave it out, and offer the label `ready-for-human`.
- **Safe outside the repo**: a ticket that changes data there (a database, the home folder, a service) runs only if the owner says so.
- **Unique**: no other candidate asks for the same behaviour. The owner picks which stays.
- **Free**: assigned to nobody but the signed-in user. Else unassign it or leave it out.

**Order** comes from "blocked by" links alone. Without one, tickets run by number. A ticket doesn't start while a blocker is open, unless that merged tonight, so link only a real need; two tickets that just edit the same file need none.

- A ticket that builds on another is blocked by it. A blocker neither closed nor in tonight's set keeps its ticket out too.
- **Shared code**: new code two or more tickets need (an error class, a lookup, a data shape). With behaviour of its own, it becomes a prefactor ticket that blocks the others. Without, it goes into the first ticket that uses it, which blocks the others.
- **No tests in the repo**: propose a prefactor ticket that adds a test framework, one passing test and the test command, and blocks every other. Its criteria are by hand, so no test agent runs into the missing framework. Until it merges, CI's install and test commands, and `setup`, must pass without the framework and its lockfile (`npm run test --if-present`, `[ ! -f package-lock.json ] || npm ci`).

Done when every candidate has every check above answered.

## 4. Ask, on one screen

1. What you found, one line each: the repo, the settings, last night.
2. The set: each ticket in or out and why, in the order it will run.
3. What you will write: new tickets, links, notes (step 5), settings, labels.
4. Every question, numbered, each with your recommended answer, so the owner replies once (`1 B, 2 yes, 3 ok`).

Their reply is the OK for what the screen lists. Done when every point is settled or its ticket is out.

## 5. Write it down

1. **Settings**: `night-flow config set setup '<command>'`, `night-flow config set envFiles '["<path>"]'`. Tell the owner the line each prints.
2. **Tickets**: `gh issue create --title <title> --body <body> --parent <spec>` with the candidates' labels. A split ticket's parts have the original as `--parent`, which makes it their spec. Links: `gh issue edit <n> --add-blocked-by <blocker>`. Duplicates: `gh issue close <n> --duplicate-of <kept>`.
3. **Answers**: a comment on the ticket (`gh issue comment <n> --body <text>`), a new criterion or one now by hand included. Agents read the issue's text and the comments of people with write access.
4. **Shared decisions**, about 12 lines: a comment on each spec whose first line is exactly `## night-flow notes`. Conventions, shared errors (name, file, how they show), what a missing record returns, where shared code lives. "Don't change" or "owner's call" there reserves a decision: the review stops a ticket that crosses it. Each agent under that spec reads only the latest such comment, so a new one repeats what still holds. For tickets with no spec, put these lines in each one's own notes.
5. **A ticket's notes**, only when it needs them: a comment on it whose first line is exactly `## night-flow ticket notes`. An older one stays in what the agents read, so say when this one replaces it. Its lines:
   - what to read first, in plain words: the repo's docs on how to seed, or run a check, by path;
   - `Allowed check: <command> on <data>`: a check CI can't run (an end-to-end run, a timing on a copy of the data) that the agents run here;
   - `Owner check: <criterion>`: a check only the owner runs, with its command. The agents neither test it nor stop on it.
6. **Labels**: create the missing ones (step 1), then `gh issue edit <n> --add-label night-flow:tonight` for each ticket in, and `--remove-label` for any other issue that still has it.

Done when `gh issue list --label night-flow:tonight --state open --limit 200 --json number,title,blockedBy` shows exactly the agreed set, with its links.

## 6. Hand over

Give the command that starts the night, to run in a terminal at the repo's root: `~/.local/bin/night-flow start`. The full path works in a terminal opened before the short command was installed. Then what applies, one line each:

- **Awake.** On a Mac, keep the lid open and the charger in: a closed lid sleeps it. On Linux, turn off suspend.
- **Remote.** Over SSH, start it inside `tmux` or `screen`. After a cut-off, `~/.local/bin/night-flow start --resume` goes on.
- **Cost.** The `Cost:` line of last night's report, per ticket times tonight's set. With no past night, give no number. `maxBudgetUsd` caps each agent run, nothing caps the night. On a subscription it counts against the usage limits.
- **Long night.** A sign-in can run out after some hours: unless `CLAUDE_CODE_OAUTH_TOKEN` is set there, run `claude setup-token` and export what it prints under that name.
- **API key.** With `ANTHROPIC_API_KEY` set (`echo ${ANTHROPIC_API_KEY:+set}`), the runs bill the API, not the subscription.

End with: nothing needs them until morning, then `/night-flow:morning`.
