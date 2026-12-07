---
name: morning
description: Morning review of a night-flow night - the report, its risky lines first, and a retro that turns its lessons into proposed checks. Run as /night-flow:morning [date].
disable-model-invocation: true
---

Show the night `$ARGUMENTS` (a date like 2026-12-04; empty = the latest night) to the owner. Their attention is the scarce part: point it at the lines that need it.

The night's **state folder** is `~/.night-flow/<owner>-<repo>/<date>/` (`<owner>/<repo>` from `gh repo view --json nameWithOwner`): `results.json`, `review.md`, `fix.json`, `night.log`, `runs/`, and the page `report.html`, one file per `claude -p`.

1. Run `night-flow report $ARGUMENTS` (it is on PATH via this plugin's `bin/`). Show it as is. Take `<date>` from its title. **A night that hasn't ended.** If its first line says the night is still running, tell the owner the report is partial and to run the morning again once the night ends, and stop. If it says the night was cut off, tell the owner; when that line names `night-flow start --resume`, offer it (they run it in a terminal; it continues the night). Go on below only if the owner wants this partial night's morning now. It also wrote the night's page, `report.html` (its `Page:` line): offer to open it (`open <path>` on macOS).
2. The report ends with a `## Review` section when the night's review ran (at the end of the night). If it is missing, run `night-flow review <date>` (a few minutes; it reviews the night branch and prints the report again) and show that.
3. For each stopped ticket, read its issue comment and say in one line what the owner has to decide.
4. Say in one line: merged count, stopped count, total cost, worst finding per axis. Then say whether the night branch is on the default branch yet: the report's first line says `night/<date> isn't on <default> yet` (with its PR once one is open) or that it is. Check it again now, since the owner may have merged since: `gh pr list --head night/<date> --state all --limit 10 --json state,url,mergeable`. Until it merges, the night's closed issues look done but their code isn't on the default branch.
5. **Risk.** Split the night's diff into **read these lines** and **routine** as [risk.md](risk.md) says. Show it, and save it as `morning-risk.md` in the state folder, so a problem found later can be checked against the bucket it was in. Check each flag before you list it, as risk.md says. Done when every hunk of the diff is in exactly one bucket.
6. **Follow-ups.** The report's `## Follow-ups` section lists what agents found outside their tickets, the same title once with every ticket that found it. If there is one, show each with a number and offer to file it, for the owner to pick: file, or skip. File only those picked, as issues in this repo: the title, the `why`, and the tickets that found it. Create the first, show its link, then the rest. Done when the owner has answered for every follow-up.
7. Answer the owner's questions by reading the code at `origin/night/<date>`.
8. **Retro.** When the owner is done reviewing, run a subagent on [retro.md](retro.md), so the night's logs stay out of this session. Give it that file's path, the state folder, the report as you showed it, and what the owner found or asked this morning. Show its proposals and ask which to file. File only those, as issues in this repo: the lesson and its evidence, the change, and when it is done. Create the first, show its link, then the rest. Lessons about night-flow itself are for night-flow's own repo: show them, file nothing there. Done when the owner has answered for every proposal.
9. **Morning notes.** Write `morning.md` in the state folder, one line each: the owner's decision for each stopped ticket, each follow-up filed (its link) or skipped, each retro issue filed, and the night PR's state. Then run `night-flow report <date>` again: it adds these notes, and `morning-risk.md`, to `report.html`, so one page holds the night and the morning. Done when the page shows a Morning section.

Then offer to open the PR `night/<date>` → the default branch, unless one is open. Never merge it: the owner does.

**A dropped night.** When the owner drops the night (`night/<date>` won't merge), its merged tickets' issues were closed but their code never reaches the default branch. Offer to reopen them: on the owner's OK, `gh issue reopen <n> --comment "The night of <date> was dropped: its change never reached <default>."` for each merged ticket in `results.json`, the first, then the rest, and close the night PR if one is open. Note it in `morning.md`.

**A conflicting night PR.** When that PR shows a conflict (`mergeable` is `CONFLICTING`: the default branch moved during the night), say so in one line with the files from `git merge-tree --write-tree --name-only origin/<default> origin/night/<date>`, and offer, for the owner to pick:
- a rebase: on the owner's OK, in a worktree of `night/<date>`, `git rebase origin/<default>`, resolve each conflict keeping both sides' intent, run the fast checks (lint, types, the unit tests for the files the conflict touched; CI runs e2e and the full suite on the PR), and show the result; the owner pushes it (`git push --force-with-lease origin night/<date>`), since a night branch is never force-pushed from here;
- a fix agent: on the owner's OK, a subagent does the same rebase and fast checks and reports what it resolved and how, without pushing.
Done when the PR merges cleanly or the owner leaves it for later; never merge the default branch into the night branch.
