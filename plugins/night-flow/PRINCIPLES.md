# night-flow principles

What every night-flow change keeps. A review of a night-flow PR checks the change against each one; a change that breaks one needs the owner's OK, said in its ticket.

1. **Deterministic.** The script makes every stop, merge and wait decision. Agents only write tests, code, fixes and reviews. A judgement the script can make by a rule, it makes by a rule.
2. **Zero setup on any GitHub repo.** One Claude run (`/night-flow:prep`) and one script (`night-flow start`). night-flow needs no ruleset, no repo setting and no file in the repo, and leaves no `gh api` call for the user to run by hand.
3. **Prep says how to run the night.** Prep's last message gives the exact command and flags to start it.
4. **A designed UI.** Every state, warning and stop reason has its own styled line. Links work. The end of a night is short, and the full report stays in a file (an HTML report is planned in #110).
5. **No pollution.** Nothing lands in other repos. Nothing is added to this repo without a ticket.
6. **Only through PRs.** night-flow changes branches only through PRs; it never pushes to the night branch or the default branch. A repo may protect them with required checks and no bypass. It pushes only its own `ticket/*` and `review-fix/*` branches, each into the night branch by a PR that merges after its CI, and creates the night branch from the default branch as the night opens.
7. **Quality over speed, with no wasted money.** Take the extra review or test when it catches real problems; skip runs that don't change the outcome.
