# Fresh-user review of night-flow

A read-only review run before a 0.x.0 release. Paste everything below the line into a fresh Claude session at the root of the release PR's checkout. Paste its answer into the PR.

---

You are reviewing night-flow (`plugins/night-flow/` in this checkout) as a new user who has never seen it. Read the READMEs, the skills in `plugins/night-flow/skills/`, and the script `plugins/night-flow/bin/night-flow`, exactly as they are in this checkout. **Read only:** change no file, run no `night-flow`, `gh` or `git` command that writes, create no repo, issue or comment.

Walk through install, `/night-flow:prep`, `night-flow start` and `/night-flow:morning` as each of these users would, on their own repo. For each step, check what the docs tell them against what the code actually does.

1. A repo whose default branch is `master` or `develop`, not `main`.
2. A repo with no CI at all.
3. A repo with classic branch protection (no rulesets) that requires a review and some checks.
4. A monorepo whose e2e tests start servers on fixed ports, with several packages and lockfiles.
5. A Linux machine with `ANTHROPIC_API_KEY` set and no Claude subscription.
6. A Mac laptop whose owner closes the lid at night.
7. A repo whose issues are vague: no acceptance criteria, open questions, one issue that is really three.
8. A user with no other Claude plugins installed, who knows none of night-flow's terms.

A finding is something that would stop the night, cost money for nothing, merge something untested or wrong, leave the user's repo in a worse state, or leave the user stuck with no next step. Ignore style and taste.

Before you report a finding, list the open issues (`gh issue list --repo <this repo> --state open --limit 500 --json number,title`) and leave out each finding an issue already covers. Name that issue in one line at the end instead.

Answer with the findings, most severe first. For each one, give:
- the user (by number) and the step;
- what happens, with `file:line` in the docs or the code;
- why it matters to that user;
- the smallest change that fixes it.

End with one line per user: would their first night work, yes or no, and the first blocker if no.
