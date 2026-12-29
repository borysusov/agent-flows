# Changelog

night-flow versions. Numbers in brackets are issues in this repo.

## 0.13.14

- **Changed**: prep's "Settled" check also looks for a contradiction with the repo's agent notes and docs, and the ticket review counts a doc or agent note that now contradicts the change as a finding, fixed in the same change (#438).

## 0.13.13

- **Fixed**: a red night PR that GitHub shows behind its base gets its one free re-run of the failed checks before a CI fix agent runs, so a flaky check no longer costs an agent run (#597). A ticket's PR in the same state gets that re-run too, then its rebase.

## 0.13.12

- **Changed**: making a worktree ready for agents and closing it is a module of its own, so the agent run's module holds only the run (#603). Nights run as before.

## 0.13.11

- **Changed**: the CI wait is a module of its own, and the night PR's wait no longer pretends to be a ticket's change (#599). Nights run as before.

## 0.13.10

- **Changed**: the night's code reads its event log through a few shared readers, and a resume no longer hands the earlier events from step to step (#600). Nights run as before.

## 0.13.9

- **Fixed**: the report and the live screen now agree on a queued ticket that never started (#598): it is waiting while the night goes on, and not started once the night has ended. A ticket started again after a resume shows on the screen only its new try: no old PR, time or fix tick.

## 0.13.8

- **Fixed**: a follow-up, or the words a ticket or the night stopped with, can no longer add a heading of its own to the report or the night PR (#605). Each follow-up, each stop and the answer to "Can you merge?" is one line.

## 0.13.7

- **Fixed**: a stray backtick in one ticket's text no longer leaves another ticket's line unquiet in the night PR, where its `@`-mention could notify someone and its "fixes #n" close an issue (#604). The report, and the follow-ups posted on a stopped ticket, are made quiet one line at a time.

## 0.13.6

- **Fixed**: night-flow no longer overwrites a commit someone else pushed to a ticket's branch when your checkout has fetched it, as an editor may do by itself (#596). It stops that ticket and says that someone else pushed, as it already did without the fetch.

## 0.13.5

What a review of the whole script found (#592):

- **Fixed**: a second night on the same day, after the first one's PR was merged and its branch deleted, gets a name of its own. It took the first night's, waited about an hour and stopped.
- **Fixed**: the report's cost counts a run that gave no answer, such as one that used up its budget. The night's log has it as `<agent's name> failed`.
- **Fixed**: the report shows the notes of the night review and the night fix. A check by hand they ask for is in the answer to "Can you merge?".
- **Fixed**: the live screen shows "fix" until the night fix has landed.
- **Gone**: the hook that blocked a push to the default branch while you run `/night-flow:prep`. Prep still never pushes; to block such pushes for everyone, protect the branch on GitHub.

## 0.13.4

Less code, the same night (#588). What you may notice:

- **`--resume`** starts the ticket it was cut off in from scratch, also when that ticket's PR was open: the old PR is closed and a new one opens, so that one ticket is built and paid for again. A night fix cut off in the middle does the same. Merged tickets stay merged and stopped ones stay stopped.
- **An agent that runs over 3 hours** stops its ticket. It no longer gets a second run of up to 3 hours.
- **A stopped ticket you run again** loses its old worktree, with any file or commit that never reached GitHub.
- **The ticket review** finds changed tests and check settings in the diff itself, for any tool, not from a list of known file names.
- **An old `.night-flow.json`** in a repo and nights from before 0.13.0 are ignored without a word, and the old `--v2` flag is a mistake like any other.
- **Fixed**: the live screen could end a night when a ticket you ran again replaced its old PR.

## 0.13.3

Clearer instructions for the night's agents (#520):

- **Fast checks** are now spelled out for the CI fix, review fix and rebase agents: lint, typecheck and the unit tests for the files they touched.
- **The test agent's time limit** no longer needs a `timeout` command, which a Mac doesn't have.
- **Screenshots**: the code agent no longer saves images nobody sees; the PR says what to look at instead.

## 0.13.2

- **Keep it simple (KISS)** is now the first principle that every night-flow change is reviewed against (#520): no special cases, and no code for what no real night has hit, unless it could lose work or merge something wrong. The other principles move down by one.

## 0.13.1

The code from before 0.13.0 is gone, and `--v1` with it (#534).

- **Nights from before 0.13.0** can no longer be resumed, shown or reviewed: to finish one that was cut off, use 0.13.0 or the version that started it before you update. Their folders in `~/.night-flow/<owner>-<repo>/` stay as they are, reports included; `night-flow` says so when it finds nothing newer.
- **The commands** `check`, `clean` and `cost` are gone: like any unknown command, they print the usage. `night-flow config` still says how to move a `.night-flow.json`.
- **The hooks**: the one that kept the current command for the old live board is gone. In a session where you ran `/night-flow:prep`, a push to the default branch is still blocked, by about 80 lines instead of 430.
- **The skills** no longer describe files, answers and statuses only the old code had.

## 0.13.0

The new night is the default (#533). `night-flow start`, `report`, `review`, `config` and `setup` run the new code, which 0.12.12 to 0.12.38 built behind a flag. `--v1` after a command runs the old code, in this release only.

**What the new night does differently**

- **One ticket at a time.** Each ticket starts from the night branch as the last one left it. The order is by number, and a ticket runs after the ones that block it.
- **The review judges what scripts used to.** The script checks only what git and GitHub can prove, and gives the review a list of the test files and check settings that changed. Whether a test got weaker, a loosened setting is fine or a doc is out of date is the review's call. Every commit an agent makes is reviewed before it merges, a CI fix and a rebase too.
- **One failure rule.** A failed `gh`, `git` or `claude` call is tried again for about an hour, then stops only its own ticket, in the call's own words. The same words on two tickets in a row stop the night.
- **A PR whose checks were all skipped doesn't merge.** Nothing tested it, so it stops like a PR with no check. A skipped or neutral check beside one that passed changes nothing.
- **A live screen** in the terminal: progress, each ticket, what runs now and the cost. In a pipe or a file it is one plain line per event.
- **Five settings, kept outside the repo**: `setup`, `envFiles`, `model`, `maxBudgetUsd` and `maxFixTries`, in `~/.night-flow/<owner>-<repo>/config.json`.
- **Two labels**: `night-flow:tonight` and `night-flow:stopped`.
- **Issues close when you merge the night PR**, not as each ticket merges. A stopped ticket keeps its branch and its PR, as a draft with the reason.
- `/night-flow:morning` describes this night. What a night of the old code needs is on a page of its own.
- The READMEs and their pictures are new (#559).

**What was removed** (all of it still there with `--v1`)

- Tickets side by side: `start --cap N`, the `lane:*` labels and `night-flow:solo`.
- The labels `night-flow:model-sonnet` and `night-flow:tests-off`.
- The setting `requiredChecks`: the night waits for every check on a PR. And guessing `setup` from a lockfile: prep proposes the command, and you agree to it.
- The commands `check` (prep looks at the repo itself), `cost` (each report has its cost) and `clean`. Without a flag they still run the old code, and know only its nights. The new night deletes no old night's folder.
- The page `report.html`, the report's list of gaps in night-flow, and the box at the end of a night.
- The rules that read code or text to decide meaning: protected test lines, red flags, out-of-date docs, and the kinds of stops.
- Second tries, and work kept from one night for the next. A stopped ticket you label again starts from scratch.

**Coming from 0.12**

1. Finish or drop a night that was cut off first: `night-flow start --v1 --resume`. The new `report`, `review` and `--resume` see only the new code's nights, in folders named `v2-<date>`, and leave the old ones beside them as they are. For those, add `--v1`.
2. Run `/night-flow:prep`. It makes the two labels and proposes `setup`. Look at `night-flow config`: a `setup` that 0.12 took from your lockfile is empty now, and until it is set agents start with nothing installed. The five settings you had set stay. A `.night-flow.json` in the repo is not read; `config` prints the commands that move it.
3. Delete the labels `lane:*`, `night-flow:solo`, `night-flow:model-sonnet` and `night-flow:tests-off` if you like: the new night ignores them.
4. `start --cap N` is an unknown flag now: leave it out.
5. Don't run an old-code night and a new one on the same repo at the same time: neither sees the other.

## 0.12.38

- The ticket review now catches a change that reaches past its ticket (#582). A shared value the change alters (a constant, a default, a setting) counts like a changed function: the review looks at every other use of it. And a `decision` note that tells of behaviour the ticket didn't ask for no longer settles it: the review judges what the note says, and only a choice the ticket leaves open stays a decision. Before, a wait shortened for one measurement could shorten another's too, and pass because the note said so. Skill text only, for the old code and `--v2` alike.

## 0.12.37

- With `--v2`, two failures now say what is wrong (#581). The start check read only the repo's first 200 labels, so on a repo with more it could say the night's labels are missing although they exist; it now reads them all. And when git can't reach origin as `night-flow review` starts, the command ends with git's own words instead of "an error night-flow didn't plan for", with no traceback, and the night's report stays as it was; a later `night-flow review` runs as usual.

## 0.12.36

- With `--v2`, the night review and the night fix now read what each merged ticket's `partial` notes say is left undone, under that ticket's text (#580). The review saw only the ticket, so it could report a part the owner was already told about, and when the night fix couldn't do it, "Can you merge?" said no over it. Now such a part is a finding only when a fix on the night branch could do it or the note is wrong. The same holds after `--resume` and for `night-flow review --v2`. The script only passes the notes on: what they mean for a finding is the review's call.

## 0.12.35

- A ticket whose change meets an acceptance criterion only in part now ends the night as partly done (#578): the report says what is left, and the night PR says `Part of` instead of `Closes`, so its issue stays open. An agent that couldn't meet a criterion in full could test and build a narrower one and note that as a decision, and the ticket counted as done. Now the test agent and the code agent give a `partial` note with what is asked and what is left out, or ask when the owner's answer would change the code; the ticket review holds each criterion's own words, not its test's, against the change, and adds the note when it is missing. A choice the ticket leaves open and a check by hand don't make a ticket partial. Only what the agents are told changed: the script has no new rule.

## 0.12.34

- The live screen is readable on dark and light terminals (#574). Its text was in "bright black", which many dark themes make almost invisible, and what runs was in bright white, which disappears on a light one. Now the text is in the terminal's own text color and what runs is bold; green and red stay for merged and stopped. The layout, the words and the spinner are as before, and there is nothing to set.

## 0.12.33

- With `--v2`, the report can say yes to "Can you merge?" once `night-flow review` ran on a night that stopped early (#573). The early stop skips the night's review and its PR; `review` runs both, but the report went on saying "No: the night stopped". Now only what happened since that review began counts against merging. The report still says that the night stopped and with what words, and lists the tickets that never started.

## 0.12.32

- `/night-flow:prep` prepares the night `--v2` runs, and is much shorter (#572). It no longer plans lanes or offers labels for tickets that run alone, on Sonnet or without a test agent: tickets run one at a time, and only "blocked by" links order them. It runs only commands the new code has: instead of `night-flow check` it looks at `gh`, `claude`, the default branch, the repo's rules and the workflows itself, and says so when CI doesn't run on PRs into `night/**`. It makes the night's two labels, proposes a `setup` for all of the repo's lockfiles when none is set, asks everything on one screen, and leaves out an issue that an open night PR already closes. Its last message gives `night-flow start --v2`. For a night of the old code, use 0.12.31's prep.

## 0.12.31

- With `--v2`, a PR no longer counts as green before its own CI starts (#569). GitHub lists checks per commit, so on a repo whose CI also runs on every push, the push's finished check already shows on a PR as it opens, some seconds before the PR's own run is listed. night-flow now takes CI's word on a commit only once GitHub lists a workflow run that a pull request started for it (one that was skipped doesn't count), or a minute after its first look at that commit when there is none. It holds for a ticket's PR, the night fix's and the night PR, and for every commit pushed to them. A repo whose CI runs on pull requests waits no longer than before; one with CI only on push, or from another app, waits up to a minute per commit while its checks run.

## 0.12.30

- With `--v2`, the smaller gaps before 0.13.0 are closed (#558).
  - **CI and merges.** A deploy that waits for an approval no longer holds a ticket's CI wait. night-flow believes what GitHub says about a PR only for the commit it pushed, so an old conflict costs no rebase try, and when GitHub hasn't worked out yet whether a refused PR can merge, it waits for the answer.
  - **Someone else's push.** A commit someone pushes to a ticket's branch during the night stops that ticket at once and the report says so, whether night-flow is waiting for CI, pushing, merging or replacing an old branch.
  - **Reviews.** Files a ticket review's test run rewrote are undone instead of stopping the ticket. The review's findings are in the events, not only their count.
  - **On GitHub.** A ticket PR's body is what the code agent wrote for it, its @-mentions and closing keywords made harmless. Every comment and PR body ends with a line saying night-flow wrote it. A stopped ticket's comment names its night, and `--resume` marks a stopped ticket the cut-off night didn't get to mark.
  - **Cleanup.** A merged ticket's worktree, temp folder and `ticket/<n>` branch are removed, on GitHub too; its PR keeps the commits. A branch with a later commit on it stays.
  - **Agents** get none of the Python environment night-flow was started from (an active venv, `PYTHONPATH`, `PYTHONHOME`). One that used up `maxBudgetUsd` stops only its ticket, also twice in a row.
  - **Reports.** An error night-flow didn't plan for shows only its kind in the report, which may go on GitHub; its message is on the terminal and in `traceback.txt`. `night-flow report --v2` says whether an unended night is still running or was cut off.
  - **Skills.** `/night-flow:morning` reads a `--v2` night's files, and each skill says what to answer when its answer has only `done`, `question` and `blocked`.
  - Issues are not assigned to you while their ticket runs: the redesign doc says why.

## 0.12.29

- With `--v2`, a stopped ticket you label `night-flow:tonight` again starts from scratch (#557). Put your answer on the issue: its agents read it. The next night says on the old draft PR which night replaces it, closes it (its commits stay readable there), replaces the `ticket/<n>` branch, and takes off `night-flow:stopped`. A ticket that stopped before it had a branch or a PR starts again too, and so does a merged `partial` one. night-flow replaces a branch only when a night's events on this computer show it made the branch's last commit; a branch with your own commit on top, or one from another computer, stays, and the report says to delete it if that work can go. So does one from a night that was cut off or couldn't take the label off, since nobody labelled its ticket again: `--resume` continues the latest cut-off night. The old worktree goes too, unless it holds files or commits that aren't on GitHub.

## 0.12.28

- With `--v2`, one night runs per repo at a time (#556). While a night runs, or a review of one, `start`, `start --resume` and `review` on the same repo refuse, name the running night and change nothing; before this, `--resume` could remove a running night's worktree, and a second `start` could take the same tickets. `report` and `config` still work, and nights of two repos run side by side. The operating system holds the lock (on `running.lock` in the repo's folder under `~/.night-flow`), so after a crash or a kill the next command runs with nothing to clean up, even when an agent left a server running. `report` on a night that hasn't ended no longer says it was cut off, since it may be running. The lock covers `--v2` on one machine: nights without `--v2` don't take it.

## 0.12.27

- With `--v2`, a failure that waiting can't fix stops the night soon (#555). Signed out of `claude` or `gh`, out of credit, or another request the Claude API refuses: the ticket stops at once in the service's own words, and the second such ticket in a row stops the night. night-flow reads this from what the tools give (an HTTP status, an exit code, `claude auth status`), not from wording. A night started signed out of `claude` says so in plain words again. Outages, rate limits and a stated reset time are waited out as before. A stop quotes claude's message, not its whole JSON answer, and two failed calls that differ only in an id, a commit or a number now count as the same, so an outage of about an hour on two tickets in a row stops the night whatever ids GitHub prints. Two tickets in a row that hit `maxBudgetUsd` stop it too. A PR that shows no check for 5 minutes, with no workflow run going for it, stops its ticket; a run that waits for a runner still gets the whole 3 hours. An agent that hits its 3-hour limit runs once more, in a fresh worktree at the commit it started from, with setup run again; if that one stalls too, the ticket stops.

## 0.12.26

- With `--v2`, your own git setup and odd bytes can't break a night (#554). Your git hooks no longer run on night-flow's own rebases and pushes; an agent's commits still run them. Your `diff.external`, textconv, color and prefix settings no longer change the diff a review reads, a file you hide with `status.showUntrackedFiles` still counts as not committed, and `push.followTags` no longer pushes your local tags. A byte that isn't UTF-8 in a diff or a log reads as `�` instead of ending the night. An error night-flow didn't plan for now ends the night like a stop: the event and `report.md` say so, the terminal comes back, the traceback is kept in `traceback.txt` in the night's folder, and `night-flow start --v2 --resume` goes on from there. If it comes back, that resume ends the same way, and nothing starts another one by itself.

## 0.12.25

- With `--v2`, the report never says yes over a finding left unfixed (#553). A fix agent, the night fix's or a ticket's review fix, answers which findings it didn't fix and why. The report lists each one with its reason, under the night review or under its merged ticket, and "Can you merge?" says no and names it, so you decide. A finding that a later fix took care of isn't listed. The night fix's own PR no longer says its agent fixed every finding when it left some. The skills now say which answer fields are only for the old code's nights.

## 0.12.24

- With `--v2`, a ticket blocked by another of tonight's tickets starts once that one merged into the night branch (#552). Its issue closes only when you merge the night PR, so before this such a ticket never started. The queue still goes by number, but a blocker now runs before the tickets it blocks. A blocker that stopped, didn't start or isn't one of tonight's and is still open keeps the ticket from starting, and the report names it, one in another repo as `owner/name#n`. Tickets that block each other in a circle don't start, and the night goes on. `--resume` keeps the same order and the same rule.

## 0.12.23

- With `--v2`, each ticket has one current list of decisions, checks by hand and partial notes (#549), so the report no longer gives the same check two or three times in different words. Each later agent on the ticket reads the list so far (`owner-notes.md`) and answers with the whole list after its work: it keeps what still holds, merges what says the same and drops what its work made moot. The report shows the last list, one line per note, and `Part of #n` follows it. An agent run that gives no list leaves the earlier one as it was, and a resumed night goes on from the list as it stood at the last push. Follow-ups are collected from every agent, as before.

## 0.12.22

- With `--v2`, a ticket that ended (merged or stopped) loses `night-flow:tonight` (#548), so a second night before you merge the night PR no longer starts it again. A ticket the night never started keeps the label. To run a stopped ticket again, label it again: it starts once origin has no `ticket/<n>` branch, and a worktree an earlier night left on that branch no longer stops it (that worktree keeps its files). `--resume` takes the label off tickets that ended just before the night was cut off, and leaves one you put back since. When GitHub won't take the label off, the ticket's end stays as it was, the night goes on, and the report says the label is still there.

## 0.12.21

- `night-flow start --v2` (and `--resume`) shows a live screen in the terminal (#546), in a minimal style: no boxes or border lines, gray for everything, white for what runs now, green for merged and red for stopped. Top to bottom: the repo, the time, how long the night has run and its cost; progress (a bar, then merged, stopped, running and waiting counts); one line per ticket (a merged one with its time and cost, a stopped one with its reason in short, the running one with its step), the waiting ones folded into one line when they don't fit, then the earliest ended ones; what runs now (the ticket, its PR and time, its steps from tests to merge, and what the step does, or the night's end); the latest three events; and how to stop and go on. It opens before the first outside call with a spinner, redraws about ten times a second, and is drawn from the night's events alone, a resumed night's earlier ones counted. On the night's end, a stop or Ctrl+C the terminal comes back with a short summary and the report's path. In a pipe, a file, CI, a dumb terminal or one smaller than 60 by 20, the plain event lines print as before. The `reviewed` event now says how many findings the review gave (`found`).

## 0.12.20

- The new code's agents read what prep wrote for the night (#544). Each ticket's worktree gets the spec it belongs to (GitHub's parent issue, else the issue its `## Parent #N` line names) with its trusted comments as `spec.md`, prep's shared decisions (the latest comment on that spec from someone with write access whose first line is `## night-flow notes`) as `notes.md`, and, when the night has more than one ticket, tonight's list with this ticket marked as `tonight.md`. The test, code, review, fix, CI fix and rebase agents' prompts list them; the ticket review checks the change against `notes.md` as its skill says, and a change that crosses a line there stops the ticket before any fix try. The night review and the night fix get `spec.md` and `notes.md` of every spec tonight's merged tickets belong to. A ticket with no spec, or a spec with no notes, gets no such file. A spec line naming an issue the repo hasn't (GitHub answers 404 or 410) gives no `spec.md`, at once, and the test and ticket skills say to answer `blocked`, naming it; GitHub failing otherwise is tried again under the one failure rule.

## 0.12.19

- The rest of the new code's command line (#532): `night-flow report --v2 [<night>]` prints a night's `report.md`, made again from its events, and says when the night was cut off; `night-flow review --v2 [<night>]` runs an ended night's end again (the night review, a night fix of its findings landed on a branch of its own, `review-fix/<night>-again-<k>`, the night PR's CI and its body), and a night that merged nothing runs no agent; `night-flow config --v2 [set KEY VALUE]` shows or sets the settings; `night-flow setup --v2` installs the launcher. `report` and `review` read only nights the new code made (`v2-*` folders); old nights keep their `report.md`. `start --v2` now keeps a Mac awake and stops as Ctrl+C does when its terminal closes.
- The new code's settings are five keys in `~/.night-flow/<owner>-<repo>/config.json`: `model`, `maxBudgetUsd`, `maxFixTries`, `setup` and `envFiles`; the old code's other keys in that file are left alone. A wrong value stops the start in one line. `setup` runs in each worktree before its agents, in their environment (a failure stops that ticket in its own words), with the venv it makes first on the agents' PATH; `envFiles` copies only the git-ignored files it names, and each named file not copied is an event.
- A repo's `.night-flow.json` is no longer warned about all night (#444): `config --v2` names each of its settings that differs from the config, with the command that moves it, and a night logs that once; once moved, nothing more is said. Prep's skill says to move them.
- Each agent's prompt lists the handoff files written for its run (#459), and the skills read their handoff files as optional, with no "each if it exists" lists, so they work for the old code too. Prep's skill now gives the advice the old start checks printed: the short command on PATH, a long-night token, an API key that bills the API.
- The new code's agents can no longer push through a push URL the repo's own config sets, nor to an explicit URL: the fence first drops every configured push URL, a push over HTTPS finds no stored credentials, and git's ssh refuses a push while fetching over SSH (a git dependency) still works. A new hook, `hooks/fence.py`, blocks only what the environment can't for those agents: `git stash` but `list` and `show`, and `git reset --hard` in a night worktree; the old hook leaves them alone and works as before for the old code.

## 0.12.18

- `night-flow start --v2` now ends the night (#531). After the last ticket, the night review agent (`/night-flow:review`, with the merged tickets in `tickets.md`) reviews the whole night's change from the night start tag; its skill now starts from the change's file list (`git diff --stat`) and reads each file's diff it needs, never the whole diff in one read, in the old code too (#460). Its findings go to the night fix agent (`/night-flow:fix`, with `findings.md`) on `review-fix/<night>`, whose commits take the same landing as a ticket's change: the ticket review over only them, its fix loop, CI with a re-run and CI fixes, rebases, the merge into the night branch. A night fix that changes nothing leaves the findings to the owner. Then the night opens a draft PR from the night branch into the default branch, waits for its CI, and on red re-runs once, then sends a CI fix agent on `review-fix/<night>-ci-<k>`, whose commits get a delta review and merge into the night branch, up to 2 CI fixes. night-flow never merges the night PR. Its body is `report.md`: the owner's decision first when the night review asked one, then whether you can merge (why not, first), one line per ticket with the code agent's words and its notes (decisions, checks by hand, partial), not started with why, the night review's findings and what came of them, the follow-ups, the cost, and `Closes #n` for each merged ticket (`Part of #n` for a partial one), so merging the night PR closes them. The body goes through `quiet()` (no @-mention notifies, no agent's closing keyword closes) and is cut to fit a PR. An agent's notes are typed in its answer (`decision`, `by hand`, `partial`, `follow-up` with a topic); follow-ups are listed once per ticket and topic, and a stopped ticket's follow-ups go in its stop comment, not the night PR (#455). A night cut off during its end resumes there: a review that finished isn't run again, an open night fix or CI fix PR goes back to its CI wait, and the night PR is found, not opened twice. A night that merged no ticket has no review and no night PR.
- The `ticket` skill's summary and decisions name no `.night-flow` file, and the old code's shared rules drop the clause about background commands (background tasks are off already) and ask agents not to repeat a follow-up already listed (#462, #455).

## 0.12.17

- `night-flow start --v2 --resume` continues a night that was cut off (#530): Ctrl+C, a closed lid or a crash. It takes the repo's latest v2 night, which must have opened and not ended (a finished night now logs `ended`; one cut off doesn't), and works from GitHub and the night's own `events.jsonl` alone, no other state file: tonight's list is the night's `queued` events, not a fresh queue read. A ticket whose events show it ended keeps its end (merged, stopped, or not started); one that started is picked up where GitHub shows it: a PR merged into the night branch is done, a draft PR stays stopped, an open PR goes back to its CI wait at its head on GitHub (a fresh worktree there; every pushed head had its review) with the fix tries already taken still counted, and anything else starts again in a fresh worktree. Tickets not yet reached start as they would have. The same-words rule counts the tickets before the cut, and the report shows only the resumed run's night stop, so a cut and resumed night ends as an uncut one would. Nothing is undone: no PR is closed and no branch deleted. A failed `gh pr merge` after which GitHub shows the PR open and clean at the same head is now tried again under the one failure rule instead of stopping the ticket at once; a merge state GitHub shows for a rule (blocked, behind, conflicting) still stops or rebases at once. `start --v2` without `--resume` opens a new night as before.

## 0.12.16

- `night-flow start --v2` now has the one failure rule (#529): every gh, git and claude call goes through one gateway, and a failed one is tried again after growing pauses (30 s, 1, 2 and 5 minutes, then every 10 minutes, about an hour in all), each wait one line on the terminal, before it stops only its ticket in the call's own words. A reset time the service states is honoured: claude's usage limit in its output, GitHub's rate limit in `gh api rate_limit`; one more than 5 hours off stops at once. Every call has a time limit (10 minutes for gh and git, 3 hours for an agent run), so a hung call fails under the same rule. A call whose failure is its answer is a check and stops at once, as before: a rebase conflict, a merge GitHub refuses, a start check, an agent run that spent money and failed (on its budget, say), which a re-run would only pay for again. A write is looked up before it is sent again, so one that landed and errored is never doubled: the PR, a push (the night branch and its start tag go in one atomic push), the stop comment; a merge that errored is read back and counts as merged when GitHub shows it merged. An outage longer than the window stops tickets one by one, then the night by the same-words rule; a ticket that GitHub won't let the night mark stopped says so in the events and the night goes on. A merged ticket is never marked stopped by a later failure. Ctrl+C stops the night with nothing more sent to GitHub, writes the report and exits 130; the next `start --v2` leaves that ticket alone (its branch is on origin), so it merges and comments only once.

## 0.12.15

- `night-flow start --v2` now gets a ticket's PR past red CI, a moved night branch and a refused merge (#528). Red CI: the script re-runs the failed Actions runs once; still red, the CI fix agent (`/night-flow:ci-fix`, with the failed jobs' logs in `ci.log`) fixes it, its commits get a delta review, and the PR is pushed and waits again, up to 2 CI fix tries; still red after them stops the ticket. Behind or conflicting with the night branch, as GitHub's `mergeStateStatus` says (also when GitHub refuses a merge): the script rebases onto the night branch and pushes with `--force-with-lease`; a conflict goes to the rebase agent (`/night-flow:rebase`), whose resolution gets a delta review; up to 2 rebases. Any other merge refusal (a ruleset, branch protection) stops only that ticket, in GitHub's own words. A delta review is the ticket review over only the commits since the branch's last approving review (`delta.md` says why, `diff.patch` holds them), with the whole fact list; every agent commit gets one before the merge, and a CI fix or rebase agent's change to `.github/workflows/` stops the ticket too. The `ci-fix` skill reads `review-gate.md` as optional and `ticket-review` reads `delta.md` as optional, so the old code works as before.

## 0.12.14

- `night-flow start --v2` now fixes review findings instead of stopping on them (#527): the ticket review's findings go to the review fix agent (`/night-flow:review-fix`, with `review-findings.md`), then the review runs again, up to 2 fix tries; findings that still stand stop the ticket with the review's words. Before each review the script writes a fact list (`fact-list.md`), from git alone: the files the test agent committed and the commits that changed them since, the test files from before the ticket that the branch changed, and the check configs it changed, each with its commits' messages. A later agent may change those with a reason in its commit message, and the ticket review accepts or refuses each change (ADR 0003); the new code freezes no test lines. Any agent change to `.github/workflows/` stops the ticket for the owner before any review. Each ticket review now re-runs at least one targeted check itself (#461), in the old code too. The `ticket` and `review-fix` skills read the new `review-gate.md` as optional, so the old code works as before.

## 0.12.13

- `night-flow start --v2` now works through the whole queue, one ticket at a time in queue order, each from the night branch the one before left (#526, #426). Tonight's list is fixed when the night starts. Before each ticket the script checks plain GitHub facts: still open, still labelled for tonight, not a spec (the `spec` label or sub-issues), no open blocker, not assigned to someone else, no `ticket/<n>` branch on origin from an earlier run; a ticket that fails one doesn't start and the report says why. A stop (an agent's `question` or `blocked`, or one the script makes) stops only its ticket: its PR goes back to a draft with the stop words as a comment and the `night-flow:stopped` label, or with no PR yet the comment goes on the issue; the issue gets the label either way, and the night goes on. The same stop words on two tickets in a row stop the night. `report.md` lists every ticket: merged with its PR, stopped with its words, not started with why. No lanes, cap or solo in the new code.

## 0.12.12

- Opt-in `night-flow start --v2`, one ticket, happy path only (#525): the first slice of the rewrite in #520, in a new `bin/nf/` package beside the old code, which stays the default (`start` without `--v2`, and every other command, runs it unchanged). It runs five start checks (gh and claude signed in, origin is gh's repo, the default branch isn't already red, the night's labels exist), opens the night branch and its start tag, and takes the first queued ticket: its worktree on `ticket/<n>`, the test agent, the code agent and the ticket review agent through the existing skills, then the script pushes, opens the PR, waits until every check on that head finished (at least one reported, no workflow run still going), and merges with `--match-head-commit`. Agents run with no GitHub token, an empty gh config and a push URL that can't push. Each step is one line in `events.jsonl` and on the terminal, and `report.md` says what merged or why it stopped. Its nights live in `~/.night-flow/<owner>-<repo>/v2-<id>/`. No review fix, red-CI fix, retries or resume yet: any of those stops the ticket with its words.

## 0.12.11

- `PRINCIPLES.md` and `GLOSSARY.md` now describe the redesign decided in #520, ahead of the code (#524). "Deterministic" and "A designed UI" give way to: code checks facts and agents judge meaning, one stop shape, GitHub decides what merges, one failure rule, every agent commit reviewed (agent changes to `.github/workflows/` always stop), GitHub holds the state, agents fenced by their environment, and one ticket at a time; the other five principles keep their numbers. The glossary drops lane, protected lines, second try, kept work, kind, tidy, GitHub down and red flag, and adds stop words, the one failure rule, fact list and delta review. The 0.12.x code still works the old way until the rewrite ships.

## 0.12.10

- A test writer that answers `no-tests` and commits nothing no longer stops the ticket (#514). Before, it stopped unless every criterion was marked by hand, even when existing tests already covered the ticket. Now the implementer gets the test writer's reason and writes any acceptance test still missing, as with tests off, and the ticket review judges the result as usual. A `no-tests` that commits something still stops.

## 0.12.9

- A night fix that answers done with no commits and leaves every review finding to the owner is no longer a stop (#512). Before, it stopped as "the night fix agent said done but made no commits", which hid why. Now the review fix is recorded as left to the owner, with each finding's reason and the fix's merge danger, and it is no gap. A done with no commits that left any finding unaccounted for still stops as before.
- When the night review leaves one or more findings to the owner, the report's first line, the page, the end box and the night PR's summary now say "Night PR <url>: don't merge yet, the review left N finding(s) for you to decide: <reason>" before any "merge its PR" line (#512). Before, the first thing the owner read told them to merge.

## 0.12.8

- The ticket review checks the change against prep's notes for the ticket: `.night-flow/notes.md`, and the ticket's text and trusted comments (the owner's answers prep posted, and its `## night-flow ticket notes`). A change that crosses a "don't change", "owner's call" or "stop and ask" line in them stops the ticket for the owner, before any fix try, with the note it crossed, the numbers and the options; a finding a note applies to names that note (#515).

## 0.12.7

- The guard hook lets the read-only `git stash list` and `git stash show` through, so an agent's check command that only looks at the stash is no longer refused whole (#513). Every other stash form, and any it doesn't know, stays blocked.

## 0.12.6

- A stop during the night's end, after the queue is done, no longer pays for the night review twice (#504). Each end chore that finishes (the review and its fix, the night PR's CI, each cleanup, the night PR's description) is recorded in results.json, and `night-flow start --resume` goes on from the one the stop cut off. A stop during the night PR's CI runs only that CI again; a cleanup chore that failed runs once more. A ticket the resumed night runs makes the whole end due again, review included.
- A ticket inside its merge when Ctrl+C, a hang-up or a crash stops the night has its PR read before it is recorded (#504). If GitHub merged it before the stop killed the call, the ticket is recorded merged, its issue closed and its branch removed, not stopped. The stop waits up to 10 seconds in all for such merges to show; one that shows later, `--resume` finds as before.
- After a hang-up, each ticket in flight, and the night review or its fix if it was running, says "stopped: the terminal closed", as night.log does, not "stopped by you" (#504). The report and the live view show it, it is no gap, and `--resume` runs the ticket again as after Ctrl+C.

## 0.12.5

- A CI or review fix may now add or raise a protected test's own timeout (#506). Before, a test that ran over vitest's 5 s limit on a slow CI runner could only be fixed by changing the test writer's lines, which stopped the night PR. Now `}, 10000)` closing an `it`/`test`/`describe`/hook call, `{ timeout: 10000 }` right after a test's name and pytest's `@pytest.mark.timeout(N)` above a test pass the guard when the rest of the test is unchanged; a lowered or removed timeout, a timeout of 0 (no limit), or any other change to those lines still stops. The README lists the forms covered.

## 0.12.4

- A ticket that only asks for a test now opens its PR with the test writer's commits when its test already passes and the implementer says done with no commits of its own (#505). Before, it stopped as "said done but made no commits", and the gap report flagged it. Such a done is believed only when the implementer left no tracked file uncommitted and its check record holds a check, every one passing; the record is the agent's own claim, so a false one costs a ticket review and CI, not a wrong merge. The stop stays for a branch with no new commits at all, as with tests off or every criterion by hand.

## 0.12.3

- A ticket whose `## Parent` line names a spec issue this repo doesn't have (deleted, moved, or copied from another repo) no longer stops with a raw GraphQL error filed under GitHub's rate limit or errors (#507). The queue looks at each such spec once a night and leaves the ticket not ready, saying "spec #N not found in this repo: fix or remove the ticket's spec line", which the report lists under tickets that never started; a spec gone after that check stops its ticket with the same reason. Any other issue GitHub can't find no longer counts as a GitHub error in the report, and GitHub down on that look is waited out as before.

## 0.12.2

- Closing the terminal or dropping SSH stops the night, or `night-flow review`, as Ctrl+C does (#499). Before, the script ended with no cleanup while its agents, each in a session of its own, kept running. Now the agents and the gh and git calls stop, the tickets in flight are stopped by you, night.log says "Stopped: the terminal closed", and `night-flow start --resume` continues the night. Nothing more is printed to the terminal that is gone, and a second hang-up or Ctrl+C can't cut the stop short. Under `nohup` the hang-up stays ignored; Windows has no hang-up signal. The README and prep's last step say to run a night on a remote machine inside `tmux` or `screen`.
- Prep has a path for a repo with no test command (#500). It says so and proposes one `night-flow:tests-off` prefactor ticket that adds a test framework and a `test` script, which every other ticket is blocked by; the CI sample runs that script once it exists (`npm run test --if-present`), so the owner's workflow lands green first.

## 0.12.1

- A workflow whose `pull_request` branch filter leaves out `night/**` now warns whenever the night starts (#498): when another workflow runs on ticket PRs, and when none does but `requiredChecks` lifts the no-CI stop. Before, `night-flow check` named it only in that stop, so a repo with `lint.yml` on every PR and `test.yml` on `branches: [master]` merged each ticket on lint alone, and the tests first ran on the night PR. The warning names the file once, with the one-line edit; a workflow that runs only on closed or labeled PRs gets none. The no-CI stop is unchanged.
- A workflow file git can't show no longer ends the preflight. As when git can't list the workflow files, the preflight counts the workflows GitHub's API lists and names none.

## 0.12.0

A release of the fixes in 0.11.8 to 0.11.16: a night now rides out GitHub outages and keeps finished work, no gh, git or agent call can hang it, the owner's git config and repo rules no longer break it, and one bad ticket or chore no longer stops the whole night.

- The tests run against a realistic fake GitHub and git (#485): state, lag, temporary and write-only outages, writes that land and still error, secondary limits, never-reporting checks, merge refusals with gh's own words, rejected pushes, deleted issues, forks and the owner's hostile git config, with whole-night tests for each. No test can reach a real remote: every night-flow test refuses https and ssh git.
- CODING-STANDARDS.md has a failure review: every change says what happens when GitHub, git or an agent fails halfway, when two tickets run at once, and what the owner sees; the review checks the answers.

## 0.11.16

- Second tries run side by side (#463, L13 of #484). Each ticket stopped as GitHub down goes back to the queue once it ends, under the night's cap and lanes, beside the tickets undone to run again, instead of one after another on the main thread. All second tries share one wait for GitHub of at most 30 minutes in all (time spent waiting, not time passed), so a night with several of them can't add an hour each; once it is spent a call fails as GitHub down, and nothing of it lasts past the second tries. A second try keeps its stop label until the queue starts it.
- A solo ticket no longer waits behind later tickets all night (#458). Later ready tickets start ahead of it for up to 10 minutes; then no new ticket starts until it has run alone. The board says which: "later tickets go first for up to 10 min", then "no new ticket starts until it does", and "waiting for solo #N to run first" for the others. The README and prep's run-alone step say so.
- A queued issue GitHub won't show (deleted, moved, hidden) no longer stops the queue (#470). Each ticket is read on its own; one that can't be read is not ready, with "can't be read" and GitHub's words in the report.
- The night's end always finishes with its report (#467). Each end chore (undoing stopped tickets, worktrees, labels, a person's commits, the night PR's description) runs on its own: one that fails is logged and the next goes on, and a ticket whose labels or PR can't be read is skipped alone. A crash during the end no longer runs the end again.
- A crash waits up to a minute for the ticket threads to end before the end chores (L11 of #484), so a ticket inside its merge is recorded merged, not stopped with its branch deleted. A merge that lands after that wait logs the crash as why its ticket stays stopped.
- A merged ticket's `#n merged` line is written first, a partial ticket's too (#476, L1 of #484): the timeline and report time it. Its issue's comment or close now uses the tolerant call: a failure is logged and the ticket stays merged.
- A branch GitHub won't delete is tried once more, then logged with what it holds back: its ticket isn't ready while it stays (L9 of #484).
- A night GitHub cuts off before it has its queue says `night-flow start` runs it again, not `--resume`, which would find nothing to continue (L10 of #484).

## 0.11.15

- A merge GitHub refuses is told apart by its reason (#471, #489). A PR behind the night branch under strict "up to date" rules ("the head branch is not up to date with the base branch", or the merge's "Head branch is out of date") rebases and merges; a rebase that applies on its own takes no rebase try and leaves no gap, since each such refusal means another PR merged. A conflict rebases as before. A PR a ruleset or branch protection blocks ("the base branch policy prohibits the merge") stops at once as `unmerged` with GitHub's reason: no rebase try, and no report gap that proposes lanes. gh's advice lines (`--auto`, `--admin`) no longer end up in the reason.
- The preflight warns about a ruleset or branch protection that requires PRs into the night branch to be up to date (#471): the night still runs, with a rebase and a CI run per behind PR.
- The preflight reads rulesets on `ticket/**` and `review-fix/**` too (#472). It stops on one that blocks creating those branches, pushing to them or unsigned commits (`required_signatures`), and warns on one that blocks force pushes (`non_fast_forward`): only a ticket that rebases after its first push stops then. Signed commits on the night branch stop it unless the repo merges by squash, the one merge GitHub signs. A ruleset the user is exempt from counts as one they may bypass, and rulesets GitHub won't show (403, 404) give no line. Classic branch protection is read once for its stops and its warning.
- The preflight stops when the checkout's `origin` isn't the repo `gh` works on, or there is no `origin` (#473): a fork whose gh default repo is its upstream opened PRs for branches that repo doesn't have. Origin's owner/name is the one GitHub gives (a renamed or moved repo's old URL is no mismatch). The stop gives both fixes: `gh repo set-default` for a night on origin, `git remote set-url origin` for one on gh's repo.
- A push GitHub's rules reject stops only its ticket (#487), under the new `push-rejected` kind with GitHub's words; it used to stop the night. A push whose lease no longer holds (the branch moved on GitHub) stops its ticket as changed by a person, and one GitHub failed on its side (`[remote rejected]` with no rule) is a network error.
- The night branch and its start tag are pushed with `--atomic` (L8 of #484): both land, or neither.

## 0.11.14

- "Changed existing tests" no longer counts a pure append (#452). A test file counts when the ticket removed or changed one of its lines from before the ticket, or inserted lines inside its tests (an extra check, an early `return`, a skip marker such as `@Disabled` or `[Ignore]` above a test, a definition that cuts a test in two). New lines after its last line don't count, nor a whole new test, function or class added between existing ones (its definition, with any decorator above it, below a line that closes a block), nor a last line git shows removed and re-added because it had no newline at its end. The fix steps' existing-test guard reads it the same way. The rule lives in the new `git/existing_lines.py`.
- One red flag per file (#452): a changed check config wins over the test flag (a `playwright.config.ts` is both), and a file's new disable comments are one flag. JUnit's `@Disabled` and `@Ignore` and NUnit's `[Ignore]` are disable comments too.
- The owner's git config no longer changes what the script reads (#474, #484 L4). Every git command runs with color off (`color.ui`, `color.diff`, `color.grep`), the `a/` and `b/` prefixes, `core.quotePath=false` and `log.showSignature=false`, and a diff, log or show without the owner's external diff or textconv; the changed-file lists use `-z`, so a path with non-ASCII letters or a quote mark reads as it is.
- .NET, Xcode and JVM test layouts are tests (#475): `MyApp.Tests/` and `AppTests/` folders; `*Tests` files in .cs, .fs, .swift, .m, .java, .kt and .scala; `*Test` files in the same, except .swift; `Test*.java` and `Test*.cs`; `*Spec.kt` and `*Spec.scala`. The match is case-sensitive and limited to those languages, so `contests/`, `Latest.swift`, `ABTest.tsx` or `BackTest.py` stay code.
- The stale-docs check no longer overflows the command line on a huge removal (#477): lockfiles and generated files (`*.lock`, `package-lock.json`, `go.sum`, `*.min.*`, `*.map`, generated protobuf code) name nothing, at most 10000 names are looked for, and they go to `git grep` in a file (`-f`).
- A diff's content line starting with `-- ` or `++ ` (a SQL or Lua comment) is a line, not a file header (#484 L3), for the red flags and stale docs.
- The rebase check no longer blames the rebase agent for a commit git dropped because the night branch already made its change (#484 L12). A dropped merge commit still stops it.

## 0.11.13

- An agent's commits are never signed (#464). Agents run with `commit.gpgsign=false`, set through `GIT_CONFIG_COUNT` after any git config the owner set there, and through `GIT_CONFIG_PARAMETERS` for git before 2.31. A `GIT_CONFIG_COUNT` that isn't a number starts again at 0 instead of stopping the night. A gpg pinentry can no longer hang an agent's commit or its `git rebase --continue` after a conflict.
- A `gh` or `git` call that runs over its 10 minutes is stopped with everything it started, a hook or ssh included (#464). Each call runs in a process group of its own, and Ctrl+C stops the calls running.
- ssh's `-o batchmode=yes` is added only to OpenSSH (#464). An owner's plink or TortoisePlink (by `GIT_SSH_VARIANT`, or else the program's name) is left as set.
- gh's bare `EOF` at the end of an error, `server misbehaving` and `Temporary failure in name resolution` count as network errors (#464).
- The README says the script's pushes skip the owner's pre-push hooks.

## 0.11.12

- The night PR's checklist lists every check the ticket notes give to the owner (#450). Prep writes an `Owner check: <criterion>` line in a ticket's notes for each check only the owner runs, whatever its criterion's tag or wording (a slow or repo-specific check); the script reads them from the latest notes comment only (never the issue's own text) and keeps each beside the criteria marked by hand, one line per ticket and check (the same criterion, its tags aside, is one check), so "Your checklist" and the risks' count include it. Agents neither test it, run it nor stop on it.
- The test writer runs its new fast tests once before it commits (#451), under a time limit (`timeout 120`). Each must fail on a failed assertion or on the missing code, never on its own code (a syntax error, a wrong import, a type error), and they must take under 30 seconds in all (a test that hits the limit is too slow); otherwise it fixes them, or answers `blocked` naming the test. It runs no end-to-end test (CI does) unless an `Allowed check:` line names it, and one it can't run is no reason for `blocked`. The "don't run, fix or judge them" line is gone.
- The ticket review still reviews the protected tests, for cost and placement too (#451). Its `test-wrong` (a test that contradicts the ticket, is too slow or sits at the wrong level) now gets the test writer's one answer, as the implementer's does, and the review runs again, without the implementer's check record once the test changed (it said the old test passed); a second `test-wrong` in the ticket, from any agent, stops it naming both and the answer.
- A start line's labels are only a lane and solo (L2 of #484): a title that ends in brackets ("Fix the bug [api]") no longer shows its bracketed text as the ticket's labels.
- A red flag the ticket review made a finding ("finding 2", "see findings 2, 3", "finding #2") is no longer listed in the night PR's risks as accepted (L6 of #484).
- What agents write goes into PR bodies quietly (L7 of #484): an `@user` or `@org/team` goes in backticks, so it notifies no one, and a closing keyword before an issue reference ("fixes #9", an issue's URL or a link to it) becomes "fixes issue #9", so it closes nothing. A mention inside a URL, an email and code spans (of any number of backticks) stay as written. A partial ticket's issue comment is quiet too, and night-flow's own `Closes #n` in a ticket's PR stays.

## 0.11.10

- A failed command's message is short and holds no argument's value (#449). It names the command's first words (`gh pr create`, `git push`), then the end of its error, at most 300 characters in all, so a PR body or title no longer fills night.log, the stop comment, report.md and the night PR's description. Which error it raises (network, GitHub, other) still reads the whole command. results.json keeps each night stop as one `{text, kind}` entry instead of a `kinds` map keyed by the stop's text; the report, its page and the night PR read both shapes, so an older night still reads.
- A `gh` or `git` call can no longer wait forever (#464). Each runs with no stdin, `CI=1`, `GIT_TERMINAL_PROMPT=0` and ssh in batch mode (the owner's own ssh command kept), and is stopped after 10 minutes as timed out. The script's pushes skip the owner's hooks (`--no-verify`), and its rebase signs no commits (`-c commit.gpgsign=false`) and skips the pre-rebase hook, so a failing hook or a gpg prompt no longer stops a ticket. `git fetch`, `push` and `ls-remote` take a lock of their own (two fetches race on one remote ref) instead of the lock of local git commands, so one slow network call no longer holds up every other ticket's local git.
- A file that isn't UTF-8 (a Latin-1 CSV) no longer stops the night (#466): command output is read with each odd byte replaced.
- GitHub's "Could not resolve to an issue" (an issue deleted or moved during the night) is no longer read as a network error (#486): only "could not resolve host" or "proxy" is. It fails at once as GitHub's answer for its ticket, instead of being tried for an hour and cutting the night off.

## 0.11.9

- A criterion whose logic has no importable seam yet no longer stops its ticket at the test writer (#445). The test writer tests it through a new module or export it names, and gives each in its answer's new optional `seams` (path, export, why); it answers blocked only when no seam could make the criterion testable. The script hands them to the implementer in `seams.md`, and the implementer creates each by moving the logic there, the original caller importing it, without duplicating it. When prep adds a criterion for a unit test, its comment now says where the code it tests lives or will live.
- GitHub down for a while no longer stops tickets or the night (#447). A `gh` call that still fails after its short tries on a 5xx, GitHub's "Something went wrong while executing your query", a timeout or a network error waits it out: 30 s, 1, 2, 5, then every 10 minutes, each call on its own clock, and GitHub counts as back for a call only once a call of its class (read or write, REST or GraphQL: REST often answers while GraphQL is down) goes through, with one night.log note that gives githubstatus.com's status. Meanwhile no new ticket starts and the running ones go on. Before a write is sent again, a look at GitHub says whether it went through (the PR opened, the merge, the comment, the closed issue, the label), and then it isn't sent again; a write not safe to repeat with no such look fails unsent. A call that still fails while calls of its class go through is no outage: it holds no ticket back, and after a quarter hour it fails as its own error. A secondary rate limit is a rate limit: it waits at least a minute. Once Ctrl+C stops the night, no `gh` call waits. After an hour only that ticket stops, under the new `github-down` kind, and a later failing call fails at once until one goes through. Time spent waiting for GitHub doesn't count against the CI timeout. With no ticket running, a queue read GitHub doesn't answer ends the queue, not the night: the night's end runs. A `gh` command GitHub refuses stops its ticket; it stops the night only when `gh` is signed out or the queue read is refused with nothing running. A rate limit more than 5 hours away still stops the night with its report. Once the queue ends, each ticket stopped as `github-down` gets one second try: an open PR with no red check goes on to its CI wait and merge, a pushed branch with no PR from opening it, any other runs again from the start. One GitHub still doesn't answer for keeps its work, and so does one Ctrl+C already kept or stopped in its second try: a resumed night picks it up. A second try counts every head night-flow pushed as its own, never a person's.
- The night's end no longer throws away finished work of a ticket GitHub stopped (#448). A ticket still stopped as `github-down` after its second try keeps its branch on GitHub and its open PR; only its worktree goes. results.json and `kept-work.json` beside the repo's nights (which `night-flow clean` leaves) record it as `kept` (branch, PR, its CI state and the commit it sits on), and the report and the night PR's description say "kept for the next night: PR #N, green". The next night that has the ticket in its queue picks it up: an open PR is retargeted to the new night branch, its own commits rebased onto it by the CI wait (never the earlier night's other tickets), and merged once green; a kept branch with no PR gets its PR opened; the ticket runs from the start only when nothing usable is left. A picked-up ticket a cut-off night left in flight keeps its work for the resumed night. A ticket stopped for its own reasons is undone as before, a picked-up one too, and kept work whose issue was closed is undone as the next night opens.

## 0.11.8

- A night agent can no longer push or merge, however it starts git (#469). The guard refused only force pushes, and `--disallowedTools` only commands that start with `git push` or `gh pr merge`, so `git -C . push`, `git -c x=y push`, `env git push` or `bash -c "git push"` got through. The guard now reads a Bash call as the shell does: a word counts only where a command starts (also behind `env`, a variable, a path, a subshell, `$(...)`, `eval` or `<shell> -c`), never in quotes, a heredoc's text or another command's arguments, so commit messages that mention these commands still pass. It finds git's subcommand past its global options and refuses each `git push` and `gh pr merge` it sees: only the script pushes, and only its own branches. Prep's check for a push to the default branch reads commands the same way.
- A night agent can no longer use `git stash` (#453). Every worktree of a repo shares one stash stack, so a parallel ticket's run could apply or drop another's entry. The guard's message points to a WIP commit, or to `git worktree add --detach` of the base to compare.
- Each `claude -p` may run for at most 3 hours (#465). One that stalls (a hung API stream, an MCP server that never starts) is stopped with everything it started; git's index lock and a rebase or merge it began are undone, and night.log says so with the run's time. It counts as a failed run: it runs once more, and a second failure stops its ticket, saying it ran past its time limit.
- A run whose `total_cost_usd` is null logs $0.00 instead of stopping the night (L5 of #484).

## 0.11.7

- A night ends with one PR, its CI already run (#440). Once the last ticket ends and the night review's fix PR merged into the night branch, the script opens the PR from `night/<id>` into the default branch as a draft (or uses the one already open). Its CI wait is a ticket's without the merge: a red check gets a re-run, then a CI fix agent on a `review-fix/` branch from the night branch, whose own PR into the night branch merges after its CI, under the same rules and `maxFixTries`. A required check that never shows on a draft doesn't hold it. A stop (a stopped fix, CI still red, a conflict with the default branch, a PR that wouldn't open) leaves why in the report's new `Night PR` line and in the PR. night-flow never merges it; `/night-flow:morning` marks it ready (`gh pr ready`) instead of opening one.
- night-flow never pushes to the night branch or the default branch (#440): a new principle, and a test that fails on any `git push` other than a ticket or review-fix branch's, the night branch created at the night's start, or a merged branch deleted.
- The night PR's description is written by the script when the night ends (#440): a summary (merged, stopped and why, not started, cost, time, the PR's CI), each merged ticket's before → after with its PR, the decisions made without the owner, the risks (red flags the ticket reviews accepted and why, the night review's findings and whether fixed, the by-hand checks), the owner's checklist (each by-hand criterion with its command) and the follow-ups. The code agent's answer has a new optional `decisions` list: the choices its ticket didn't settle. A by-hand criterion's command is the one in backticks in it (prep now asks for one), else its ticket notes' one `Allowed check:` command. Each ticket's before → after is the first line of its summary, and a body over 60000 characters is cut, pointing to `report.md`.

## 0.11.6

- A worktree an earlier night left no longer stops a new night at its start (#436). Before it opens a ticket's worktree, the night removes an earlier night's worktree that has the ticket's branch checked out; one with uncommitted changes stays, and only that ticket stops, naming its folder. A worktree that won't open for any other reason stops its ticket, not the night, under the new `worktree` kind. A night that stops leaves the tickets it never started labelled as prep left them, so a rerun picks them up.
- A test an earlier ticket of the same night added is no longer an existing test (#437). A CI fix, review fix or night fix stops its ticket only when it changes or deletes a test line that was there at the night start tag, so a later ticket may extend an earlier one's test. The ticket review still gets such a change as a red flag, worded as a test an earlier ticket added tonight.

## 0.11.5

- A stopped night fix no longer crashes the night's end (#434). A stopped fix's record has no PR, and reading the night's own commits for the report raised an error, so the night PR and the report were never made. The night now ends as usual and the report says why the fix stopped.

## 0.11.4

- The board, night.log and the report name each agent by what it does (#425). The implementer's step shows as "code agent", not "build", which read as compiling; the test writer's as "test agent", and the others as "ticket review agent", "review fix agent", "CI fix agent", "rebase agent", "night review agent" and "night fix agent". Run files and night.log's timing lines keep their run names (`build`, `tests`), so past nights still read.
- A running agent's row on the board shows the last command it started (#425), cut to the terminal's width: `$ npx playwright test`. A new Bash hook, `hooks/now.py`, writes each command to a file night-flow names in the agent's environment (`NIGHT_FLOW_NOW`); the board reads it on each redraw. The hook never blocks a command and does nothing outside a night's agent run.

## 0.11.3

- The ticket review gets the script's red flags: places where the change may have lowered the bar to pass (#420). Before the review, the script scans the ticket's diff for a changed lint, type-check, test or CI config; a new disable comment (`@ts-ignore`, `@ts-expect-error`, `eslint-disable`, `# noqa`, `# type: ignore`, `.skip(`, `.only(` and the like; one the diff only moves is none); and a deleted existing test file, or removed or changed lines of one. The review gets them numbered in `red-flags.md` and answers each in `redFlags`: a finding, or why it is right. A red flag its answer leaves without a reason stops the ticket, naming the flag.
- The ticket review no longer runs the implementer's checks again (#424). The implementer's answer carries its check record (`checks`: each command, its exit code and the tail of its output); the script keeps it with the ticket and hands it to the first review in `checks.md`. The review starts from the record, runs only a quick check it doubts or one the record lacks, and leaves heavy checks (e2e, the full suite, long scripts) to CI.

## 0.11.2

- A check prep allows for one ticket wins over the agents' rule against servers (#418). Prep writes it in a `## night-flow ticket notes` comment on the ticket as `Allowed check: <command> on <data>; may start <server>`, and the rules every agent gets say that line wins for its check. An agent that can't run a check its ticket needs stops as `blocked`, naming the check.
- Prep points each ticket's agents at the repo docs it needs, with a `Docs:` line in the same comment, and the agents read them (#421). Prep also flags a triage or agent-brief comment that disagrees with the ticket's acceptance criteria and asks the owner.
- Prep keeps the test writer on unless no part of a ticket can be tested automatically, and gives the reason when it sets `tests-off` (#422). With no test writer, the implementer adds a unit test for each new helper or piece of logic it writes.
- Prep asks everything on one screen: findings, then every question numbered with a recommended answer; steps 6 to 9 make one more screen (#423). `night-flow cost` with no finished night says there is no estimate instead of printing a cap, and prep gives no number then. Prep reads "blocked by" with a `--jq` that works whether `gh` returns a list or `{nodes}`.

## 0.11.1

- An agent no longer loses its ticket by waiting on a background check (#417). Every `claude -p` runs with `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` (Claude Code's documented switch that removes the Bash tool's `run_in_background`) and with `BASH_DEFAULT_TIMEOUT_MS` and `BASH_MAX_TIMEOUT_MS` at 30 minutes, so a slow check runs in the foreground. The rules every agent gets say to run each check in the foreground, wait for it, and never end a turn while a background command runs. A `blocked` answer that `claude -p` forced (its result came from a background command's notification: `origin.kind` `task-notification`, or a `result_index` above 0) is night-flow's own failure: the agent runs once more, logged as an agent-error gap; a second forced one is the answer. The smoke repo's AGENTS.md asks for a check of about 2 minutes before each commit, so a smoke night takes a long check.
- Local env files are no longer copied into worktrees by default (#419): one may hold real secrets or point at real data. The new `envFiles` setting names the git-ignored files to copy, as paths from the repo's root; night.log names each one copied, and each named file that isn't copied (missing, or not ignored by git). Prep warns when the clone has env files and asks the owner before it names one.

## 0.11.0

Sums up 0.10.1–0.10.30; each line's details are in its own entry below.

- Tests: when the implementer or a CI fix answers `test-wrong`, the ticket no longer stops at once. The test writer gets one try to fix its test or defend it, and the build or CI fix goes on with that answer; a second `test-wrong` stops the ticket (0.10.17, 0.10.20). The test writer writes each test at the fastest level the agents can run (0.10.20). Go `testdata/`, Django `tests.py` and Jest snapshots count as tests, so fixes can't change the ones that were there; a stale snapshot stops the ticket and you update it (0.10.18, 0.10.23, 0.10.29). A git diff the script can't read stops only that ticket, never the night (0.10.11, 0.10.22).
- CI: a look is green only once no workflow run for the commit is still going (0.10.10). A red check is re-run only after its run finishes, and a red check with no run to re-run (a status, another app's check) goes to the CI fix at once, once the commit's Actions runs are done (0.10.19, 0.10.27). The first look after a rebase that moved the branch waits a poll, so GitHub's stale conflict state no longer stops a mergeable PR (0.10.30). The CI fix gets each failed job's own log, matrix and reusable-workflow jobs included, and every list is read past its first page (0.10.27). `check` and `start` stop when a gating check is red on the default branch's latest commit (0.10.16, 0.10.27). `requiredChecks` adds to the Actions and ruleset checks instead of replacing them (0.10.16, 0.10.27). The CI wait polls every 30 s (0.10.13).
- Tickets and the queue: a ticket with no `lane:*` label is in a lane of its own, so unlabelled tickets run side by side up to `cap` (0.10.13). A merged ticket's branch is deleted on GitHub, and an undone one loses its local worktree and branch too, so a reopened ticket can run again (0.10.14, 0.10.29). The ticket review, its fix, the CI fix and the rebase run on the ticket's own settings, its `model-sonnet` label too (0.10.24, 0.10.28).
- Nights: `start` exits while the latest night still runs, also while it is still opening (0.10.12, 0.10.24). The night's tag fetch no longer fails on a tag the owner moved (0.10.15). A night review whose setup fails or runs over stops cleanly with its report (0.10.24). The night's record files are written whole (0.10.9, 0.10.23).
- The PR and the report: a ticket's PR body shows the ticket review's message (criteria map, readers, possible smells), and its "Changed existing tests" line follows a test-writer fix (0.10.28). The fix steps have their own names on the board, in night.log and in the report ("CI fix agent", "review fix agent", "night fix agent") (0.10.22).
- Setup and prep: `config` names every lockfile at the root and below it, one per kind per folder, so prep proposes one chained `setup` (0.10.7, 0.10.29); subfolder `.venv`s are excluded and on the agents' PATH (0.10.6); prep checks for tests that bind a fixed port (0.10.5). The `ticket` skill goes red → green with Pocock's `tdd` skill when it is loaded, and the review lists possible smells (0.10.8).
- Under the hood: the script is restructured into layered subpackages with a test that keeps their imports one way, and the tests moved out of the plugin to `tests/night-flow/`, so they no longer install with it (0.10.1–0.10.3, 0.10.21–0.10.26). The READMEs show which parts are the script and which are Claude (0.10.4).

## 0.10.30

- After a rebase that moved a ticket's branch (onto a night branch another ticket had moved), the CI wait's first look waits a poll, as it already does after a conflict: GitHub can still say the PR conflicts for a few seconds after the push. Before, that stale look read as a conflict, the next rebase went through on its own and took a rebase try, and a mergeable PR stopped with "still conflicts". A conflict GitHub keeps reporting still ends after the rebase tries (#178).

## 0.10.29

- A ticket undone after its PR merged (cut off, or stopped at the night's end) now loses its worktree and local branch too, not only its branch on GitHub. `Cleanup.undo` returns whether the PR had merged, and the branch-and-worktree removal is one `TicketBranch.remove`.
- `night-flow config` lists one lockfile per kind (Node, Python) in each folder below the root, as at the root: `web/uv.lock` and `web/pyproject.toml` are one project. Root and below-root lockfiles are one `Lockfile` shape, and `config` reads the root once.
- The README says a CI fix may not change an existing test, Jest snapshots included: a stale snapshot stops the ticket, and you update it.
- ruff checks line length (E501) in the plugin and its tests. Tests: every test file runs on its own (`python3 tests/night-flow/test_x.py`), each fake night has its own agent-run mark so two test runs at once don't stop each other's processes, and test helpers set no field outside `setUp`.

## 0.10.28

- Fixes from the builders, before 0.11.0. The ticket review, its review fix and its second look run on the ticket's own settings, its `model-sonnet` label too, as the CI fix and rebase already do. A ticket PR's body shows the ticket review's message (its criteria map, readers and possible smells) folded under the PR text. "Changed existing tests" are the tests that existed where the ticket's work began and its commits changed; after a CI fix's `test-wrong`, the test writer's fix may change one, so the script recomputes them and edits the open PR's body. A defended test leaves the branch as it was: the script pushes no head again and goes straight to the next wait. A stopped night review shows one evidence line in the gaps, not two. The board says "CI fix agent running", as the messages do. The stop and gap for a git diff the script can't read say "protected lines", GLOSSARY.md's word; the stop kind's key stays `test-guard`.

## 0.10.27

- Fixes in the CI wait and GitHub reads.
  - The CI fix gets each failed job's own log, read by the job id in its check's link: a matrix job ("test (3.9)") or a reusable workflow's ("caller / job") is no longer missed or mixed with its run's other jobs. The log is headed by each check's name.
  - A red commit status or other app's check waits for a workflow run of the same commit still going before the CI fix starts, so the fix gets the Actions logs too.
  - A check run with no link and no workflow is no longer counted as a GitHub Actions check.
  - The run list, the workflow list and a commit's check runs read every page, not the first 100.
  - The red-gate stop and the known failures go by the default branch's latest commit: a red run on an older commit no longer stops a night, and `night-flow start` reads the default branch's CI once, in its preflight.
  - `requiredChecks` from the per-repo file and from branch protection add to a ruleset's, since GitHub refuses a merge without those anyway; `night-flow config` says so.
  - A CI fix's `test-wrong` while another red check's log names no test writer's test stops the ticket with no test writer run, which couldn't turn CI green.

## 0.10.26

- `bin/nightflow/` is grouped into layered subpackages (#379): the basics at the top (`core`, `text`, `kinds`, `stops`, `process`, `settings`, `cli`), then `folder/`, `git/`, `github/`, `agent/` (with `agent/steps/`), `report/`, `flows/`, `night/`. Each imports only the basics and the layers below it; `tests/night-flow/test_layers.py` checks it, and CODING-STANDARDS.md names the layers. `findings_md` and `numbered` moved from `report.py` to `findings.py`. No behaviour change.

## 0.10.25

- The tests and their fakes moved out of the plugin, to `tests/night-flow/` in this repo, so they no longer install with it (#370). No behaviour change.

## 0.10.24

- Structure only, from the flow/night/queue cleanup (#377). `flow.py` is split by story: `ticket_flow.py`, `merge_flow.py` (the PR's push, CI wait, CI fix and rebase) and `review_flow.py`; each ticket has one `TicketFixes` record (its settings, fix budget and test answer) in place of the flow's dicts, and a flow's stop travels one way, as a raised `TicketStop`. Each step's brief takes its own facts and writes the handoff files its agent reads; files several agents read are written by `TicketFiles`. `queue.py` is `queue_rules.py`, with a `Candidate` per issue and a `Plan` of starts and waits. A running night is one `NightRunning` error.
- Small fixes. The night's pid is written before anything else, and a night still opening counts as running. A CI fix and a rebase use the ticket's own settings, its `model-sonnet` label too. After a `test-wrong`, the untracked files its agent added are removed too; the ones from before it (setup's output) stay. The night review's setup failing or running over stops the review cleanly. The queue shows no "default" lane and no tag for an issue without a lane label. The README says the review fix is outside `maxFixTries`.

## 0.10.23

- Structure only, from the code walk (#378). `fakes.py` is split by job: `fake_github.py` (the in-memory GitHub), `fake_launch.py` (the fake clock and claude -p) and `fake_repo.py` (a real git repo, with `cloned()` for the tests that each built their own origin and clone), beside the test-night builders. `GitHubSeam`, a `typing.Protocol`, says what `GitHub` and `FakeGitHub` share, and a test checks both match it; `FakeGitHub.try_gh` logs the error it swallows as the real one does. The night folder's names say what they hold (`read_failing_note()`, `read_failing_checks()`, `write_failing()`, `read_follow_ups()`); a fixed file's path is a property and a keyed one a method (`tmps`/`tmp(key)`, `images`/`images_of(n)`, `snapshot` for `snapshot_path()`); `REVIEW_NOT_DONE` moved to `report_gaps.py`; night.log's tests have their own file. `protected_lines.py` keeps the protected lines only: `which_tests.py` has the test-path rule, `edited_tests` and `WORKFLOWS`, and `git_reads.py` the git helpers. `broken()` returns the files and `agent_step.checked()` words the problem. GLOSSARY.md gains **Protected lines**. The night folder's record files are written through a temporary file of their own, synced to disk before the rename. One narrowing: a `.snap` file counts as a test only next to a test (`x.test.js.snap`) or in a `snapshots/` folder, so a Snapcraft package is no longer guarded.

## 0.10.22

- The CI fix, the review fix and the night fix each have their own run (`ci-fix`, `review-fix`, `night-fix`) and name ("CI fix agent", "review fix agent", "night fix agent"), so their run files, night.log lines, board lines and stop messages tell them apart. The report's timeline colours them as fixes, and ticket and night review runs as reviews (#376).
- A git diff the test guard can't read while it checks an agent's work stops only that ticket, as it already did for the flow's own reads, instead of the whole night. A night review agent that stops is logged as a review-run gap (#376).
- Structure only: `agent_run.py` is split by job, the finding checks move to `findings.py`, two steps that verify alike share one helper, and a few names say what they are (#376).

## 0.10.21

- Structure only: the CI wait's records are all frozen dataclasses, a look asks the run list and decides again at most once, and `foreign()` and `MergeMethods` moved to the modules that use them. No behaviour change (#369).

## 0.10.20

- The test writer writes each acceptance test at the fastest level the agents can run locally, and end-to-end only when nothing else covers that interface; the implementer does the same when it writes the tests itself (#359).
- When the only red CI checks are the test writer's protected tests, the CI fix may answer `test-wrong`. What it did is undone, and the same one answer as for the implementer's `test-wrong` follows: the test writer fixes or defends its test once, the branch is pushed again, and a later CI fix reads the answer. That CI fix try is given back, so with `maxFixTries: 1` a second CI fix still runs. A second `test-wrong` stops the ticket, naming both and the answer. The night fix has no test writer, so its `test-wrong` still stops it (#359).

## 0.10.19

- A red check is re-run only once its workflow run has finished; until then the CI wait looks again. A re-run GitHub refuses is logged and counts as red, so the CI fix runs: it stops at most that ticket, never the night (#380).
- A red check with no Actions run to re-run (a commit status, or another app's check named in `requiredChecks`) is red at once, so the CI fix runs, instead of waiting out the CI timeout and stopping as slow CI. A red status with no link no longer hides the other link-less ones (#383).

## 0.10.18

- Go's `testdata/` files, Django's `tests.py` (at the root or in any folder), and Jest's `__snapshots__/` folders and `*.snap` files count as tests: the test writer may commit them, and a CI fix, review fix or night fix may not change the ones that were there. The README says a repo with tests inside its code files (Rust's `#[cfg(test)]`) needs `night-flow:tests-off` (#386).

## 0.10.17

- When the implementer answers `test-wrong`, the ticket no longer stops at once: the test writer gets one try, in the `tests` skill's new fix mode, to fix its test (tests only) or answer `test-right` with why, and the build runs again with that answer in `.night-flow/test-answer.md`. A fixed test is guarded anew, so the implementer still can't weaken it. A second `test-wrong` stops the ticket, naming both complaints and the answer. The cost cap counts the two extra runs (#373).

## 0.10.16

- `night-flow check` and `start` stop with one `STOP:` line for each gating check red on the default branch: a failed job of its latest CI run in a workflow that runs on night PRs, or another app's check run or a commit status named in `requiredChecks`. A cancelled run doesn't count. No ticket can merge while it's red, so the night would pay for each ticket and merge none (#381).
- `requiredChecks` adds to the GitHub Actions checks instead of replacing them, also when set in the per-repo file: a red Actions check the list doesn't name still holds the merge. `check`'s suggested command lists only the required checks Actions doesn't run, and prep says what `null` means (#382).

## 0.10.15

- Opening the night and the night's review fetch only night-flow's own `night-start-*` tags, not every tag: a tag the owner moved on GitHub (`v1`, `latest`) no longer fails the fetch with "would clobber existing tag" and crashes the night before any ticket (#387).

## 0.10.14

- Once a ticket's PR (or the review fix's) merges, the script deletes its branch on GitHub, also for a ticket whose PR merged while the night was cut off. A merged `ticket/<n>-*` branch left there kept a partial or reopened ticket from ever running again; a branch the repo already deleted is no matter (#385).

## 0.10.13

- A ticket with no `lane:*` label is in a lane of its own, so unlabelled tickets run side by side up to `cap` instead of one at a time in one shared lane. The CI wait polls every 30 s, not 10 s: a third of the `gh` calls; a merge needs two green polls in a row, so it comes up to 40 s later. The queue's idle check and the usage-limit wait share that poll (#375).

## 0.10.12

- `night-flow start` exits with "the night of X is still running (pid N)" while the latest night still runs, instead of calling it cut off and starting a second night on the same tickets (#384).

## 0.10.11

- A failed `git diff` while the test guard reads the test writer's commits stops only that ticket, as `test-guard`, naming the diff and git's error. Before, a failed diff of one file quietly left that file unguarded (#368).

## 0.10.10

- The CI wait counts a look green only once no workflow run for the PR's head commit is still queued or running: a job with `needs:` shows its check only after the job it waits on finishes, so the first job alone could look green. The board names the runs still going, and so does the slow-CI stop if they still go at the CI timeout. A run waiting for an environment's approval (a deploy) doesn't hold the merge. A run list it can't read is not green for that look; a commit with no runs keeps the no-CI handling (#362).

## 0.10.9

- `snapshot.json`, `fix.json`, `review.md` and `already-failing.md` are written whole (a temp file, then renamed over), like `results.json`: a write cut off half way leaves the previous file readable (#367).

## 0.10.8

Skill text only.

- The `ticket` skill makes the acceptance tests pass red → green, with Matt Pocock's `mattpocock-skills:tdd` skill when the repo's own settings load it (the acceptance tests are its agreed seams) and the short loop in the skill when they don't. The `ticket-review` skill's standards axis carries Fowler's smell list from Pocock's `code-review` skill: a smell alone is never a finding: it goes in the review's message as a possible smell (#374).

## 0.10.7

- `night-flow config` also names the other lockfiles at the repo's root, each with its install, not only the first one `setup` comes from: a root with `package-lock.json` and `pyproject.toml` shows both, so prep proposes one chained `setup`. Only the first of each kind (Node, Python) counts: `uv.lock` and its `pyproject.toml` are one project (#360).

## 0.10.6

- A `.venv` in any subfolder is git-excluded in night worktrees, and each `.venv/bin` one folder down (a monorepo's `api/.venv/bin`) is on the agents' PATH, after the root venv (#361).

## 0.10.5

- Prep checks the test config (or asks) whether the fast tests bind a fixed port, and if so proposes `night-flow:solo` or one shared lane for the tickets that run them, saying why (#363).

## 0.10.4

Docs only: the same night.

- The READMEs show which parts of a night are the deterministic script and which are Claude: a table and two diagrams (one night, one ticket) in the root README, the ticket diagram in "How a PR merges", and a short "The report" section. The plugin description says one fresh `claude -p` per step, not per ticket (#371).

## 0.10.3

Structure only: same log lines, stop texts and waits.

- `github.py` holds only the `GitHub` transport; the repo facts (`ci_workflows`, `ruleset_checks`, `protection_checks`, `check_apps`, `merge_methods`, `pr_checks`) move to `repo_facts.py`. `GitHub.gh`'s `retry=` is now `safe_to_repeat=`, and `quiet()` is `try_gh()`, in `GitHub` and `FakeGitHub`. `pr_checks`' state and conclusion buckets and the merge-method fields are named constants, and `github.py`'s docstrings are shorter (#357).

## 0.10.2

Structure only: same log lines, board lines, stop texts, files on disk and exit codes (#352).

- Each step module holds one frozen `Step` record (`STEP`: its run, name, stop kind, schema, done statuses and tidy) instead of loose `RUN`, `NAME`, `KIND`, `DONE` and `tidy`.
- Every stop and gap kind is a `StopKind` enum member. `Reason` takes only a `StopKind`, so a misspelled kind fails where it is written instead of filing under the catch-all.
- `Brief` has defaults (`line=""`, `handoffs={}`, `on=None`), and each step passes only what differs.
- `done_means_committed` and `keeps_tests` are gone: each verify calls `made_commits()` and `changed_tests()` and writes its own message.

## 0.10.1

Structure only: same log lines, stop texts and waits.

- Every `gh` call goes through `GitHub` in `github.py`: the rate-limit reset and preflight's `gh --version` and `gh auth status` did not, so tests can now fake them, and a test fails if other code runs `gh` directly (#356).

## 0.10.0

Sums up 0.9.1–0.9.20; each line's details are in its own entry below.

- `check` and `start` warn before a night about what would let it go wrong: a `pull_request` branch filter that leaves out night PRs, with the one-line edit (0.9.1); a CI workflow that runs only for some paths (0.9.10); and a required check GitHub Actions doesn't run, with a `night-flow config set requiredChecks` command (0.9.15). Since 0.9.19 that command lists the Actions checks too: 0.9.15's left them out, so the CI wait stopped waiting for them. If you ran it, run the new one (0.9.19).
- Agents can't weaken tests: the test writer commits only test files, a ticket whose criteria are all by hand skips it, a `no-tests` answer is never believed, and the CI fix, review fix and night fix stop when they change tests that were there before or touch `.github/workflows/` (0.9.2).
- The script decides before an agent runs: no CI fix for a check that was already red on the default branch before the night (Actions jobs and commit statuses), no ticket review for a build that changes no file, no night review without its `night-start-<date>` tag, and the script starts each rebase itself (0.9.16, 0.9.19).
- The script checks what agents claim: a resolved follow-up stays pending until its PR merges; a rebase must keep every commit; a review finding whose `file:line` points at a file must point at a real line in it to reach a fix (`12:30` or `localhost:3000` are no pointers and still reach it), and a ticket whose every finding is dropped stops instead of merging (0.9.17 merged it with no fix); a `partial` build goes to the review to confirm (0.9.17, 0.9.19).
- Prep's cost line is a cap on a first night with no past nights: each run's budget times the most runs a ticket can take, the night's review and fix included (0.9.13, 0.9.19). It always gives the start command's full path (0.9.14) and finds lockfiles in subfolders for a monorepo's setup (0.9.11).
- Stops and reports: a night with nothing merged skips its review in one line (0.9.12); a missing queue snapshot, or a missing `night-start-<date>` tag on a night an earlier start opened, stops the night before any ticket, the tag with a STOP line saying what to do (0.9.19); Ctrl+C during the night's review or fix is recorded as stopped by you (0.9.19); `night-flow review` on a cleaned night reviews again (0.9.19); dropped findings and rejected claims each get a line in the report's gaps (0.9.19).
- Under the hood, the script was restructured and uses the glossary's words, as does the morning skill, with a new CI check that keeps them to it (0.9.3–0.9.9, 0.9.18, 0.9.20). Three small changes came with it: a stop that comes after Ctrl+C is dropped like every other instead of recorded, a network error in the night fix reads `network error: …` in fix.json, and fix.json gains `kind` (0.9.6).

## 0.9.20

Structure only: same log lines, board lines, stop texts, files on disk and exit codes.

- The code uses the glossary's words: the agent runs are `AgentRuns` (was `AgentRunner`), a ticket's branch is `TicketBranch` in `ticket_branch.py` (was `Shipper` in `night_ship.py`), and the flow's `to_merged()` (was `ship()`) takes a branch to merged. GLOSSARY.md adds **Ticket branch**. The consistency check's known hits are gone, so it enforces these words from now on (#351).
- Each module has one job:
  - Follow-ups move to `follow_ups.py`, and a step's brief, with the rules every agent shares, to `brief.py` (both out of `agent_step.py`).
  - night.log's writing and reading move to `night_log.py`, which takes the log's path. The report's timings (`spans`, `timeline`) move to `timeline.py`, and the night read back for the report to `night_files.py` (`NightFiles`, a new glossary word). Reading the runs folder is `NightFolder.read_runs()` and `run_names()`.
  - board.py builds the live board from the night's state and `View.now()`. view.py draws it, and the end box moves to `end_report.py`.
- Smaller cleanups: `NightStops.stop_ticket()` (was `skip()`), the board asks `AgentRuns.running()`, and `Flow` takes its parts by name. A night folder's path is `folder_path` and a NightFolder is `folder`, with no more `state` (`nights.nights_folder()`, was `state_root()`). `HISTORY` has one meaning (`view.DONE_SHOWN`, `stale_docs.CHANGELOG`).

## 0.9.19

Fixes from a review of 0.9.3–0.9.17.

- `check` and `start`'s warning about a required check outside GitHub Actions gives a `night-flow config set requiredChecks` command that lists every check the default branch requires, the Actions ones too, after the names already set. A set list is all the CI wait waits for, so the old command, with the outside checks only, made the Actions checks stop counting (#298).
- A ticket review finding's `file:line` is a claim the script checks only when it points at a file: a path with a `/`, a file at the top, or a bare name such as `sum.js:4` that is the one tracked file so called. `12:30`, `localhost:3000`, `example.com:443` and a name two files share are no pointers, and their findings stay. A finding that points at no real line only stays out of the fix's input, and is logged with maxFixTries 0 too: the second look and a stopped fix's reason name every finding, and when none points at a real line no fix runs and the ticket stops with them, instead of shipping (#320).
- `night-flow cost` with no past nights counts the night fix's own CI fix and rebase runs (twice maxFixTries) in the night's once, so the line is a real cap (#295).
- A cut-off ticket's run that is undone takes its pending follow-up resolutions with it: a later merge of its re-run no longer marks them resolved (#320).
- `night-flow review` on a cleaned night, whose results.json is gone, reviews as before instead of saying nothing merged (#292).
- The lockfiles below the root match only a file whose own name fits the pattern: `api/requirements/dev.txt` is no `requirements*.txt` (#294).
- A night that opens on a night branch an earlier start made stops before any ticket when its `night-start-<date>` tag is missing, with a STOP line saying what to do (#322).
- A check red on a ticket's PR is not the ticket's only when it was already failing on the default branch before the night: then no CI fix agent runs and the ticket stops with that reason. What fails before the night now counts commit statuses red on the default branch's latest commit (CircleCI, Jenkins) as well as Actions jobs, and is recorded once, when the night first opens, with the names as data in `already-failing.json`: a resumed night keeps it, so a check that went red since doesn't count. The script no longer reads the night branch's head, which after rebase merges usually has no checks (#322).
- A night whose queue snapshot is missing or can't be read stops before any ticket, as before 0.9.5, instead of running an empty queue or reading a new one. A night that started already (its branch on origin, or its results.json) never reads its queue again.
- Ctrl+C during the night's review or its fix records it as stopped by you, with no gap, instead of failing on a missing reason. A plain-text stop reaching a ticket's or the night's stop files under `stop` instead of raising. The ticket-review skill no longer asks for `blocked` on an empty diff, which the script stops first. A dropped finding and a rejected partial claim log with the new kind `claim`, so each gets its own line in the report's gaps (principle 4).

## 0.9.18

- The morning skill and its retro and risk briefs call a night's folder the night folder, as the glossary does (#350). A new CI check, `.github/scripts/check_consistency.py`, keeps the code and skills to the glossary's words, flags removed module names, and flags a constant defined twice.

## 0.9.17

- The script checks five claims agents make, instead of taking them as said (#320):
  - A follow-up an agent marks `resolved` stays open until the PR of the run that resolved it merges: a ticket's, the night fix's, or one that merged while the night was cut off. Until then, follow-ups.json holds it as `pending`.
  - After a rebase agent, every commit of the branch is still on it, by subject, or the ticket stops with kind `rebase`, naming the commits it dropped.
  - A ticket review or night review finding whose `file:line` is not a real line in the worktree goes to no fix, with a night.log line. If every finding of a ticket review is dropped, the ticket ships with no fix.
  - The build's `partial` claim goes to the ticket review in `.night-flow/partial.md`. The review answers `partial`: `confirmed` or `rejected`. Rejected, the ticket is complete and its PR closes the issue; no answer keeps the claim.
  - A fix that says a finding is fixed with no commit changing its file was already "not verified", never "fixed", since #136.

## 0.9.16

- The script decides four things before an agent runs, instead of leaving them to an agent (#322):
  - A check red on a ticket's PR and also red on the night branch's latest commit starts no CI fix agent: it is not the ticket's doing, so the ticket stops with kind `ci` and says so.
  - A build whose commits change no file (they undo each other) stops with kind `no-change` before the ticket review. A build with no commit at all already stopped that way.
  - The night review checks the `night-start-<date>` tag first: missing, the review stops before its agent with `tag night-start-<date> is missing`.
  - The script starts each rebase and hands the rebase agent the conflicted files; the agent resolves them and continues. The test guard reads the branch as it was before the rebase.

## 0.9.15

- `check` and `start` warn about a check the default branch requires (its rulesets or classic branch protection) that GitHub Actions doesn't run, such as a CircleCI or Jenkins commit status, when it isn't in `requiredChecks`: a night waits only for Actions checks and `requiredChecks`, so its PRs would merge without it. The app that ran each check comes from the default branch's latest commit (`check_apps` in `github.py`); a check that commit doesn't show gives no warning. The WARNING names the check and gives the `night-flow config set requiredChecks '[...]'` command that adds it (#298).

## 0.9.14

- Prep always gives the start command with its full path, `~/.local/bin/night-flow start`, on every OS: on Linux a terminal opened before `night-flow setup` may not find the short command even when a new login shell's PATH has `~/.local/bin`, so `check` passing isn't enough. `night-flow setup` ends with that full command and says the short `night-flow start` works in a new terminal. The check itself is unchanged (#296).

## 0.9.13

- `night-flow cost` with no finished nights prints one line instead of nothing: each agent run's cap (`maxBudgetUsd`), the most runs a ticket takes with `maxFixTries` (test writer, build, review, then one review fix and its re-review and twice `maxFixTries` CI fix or rebase runs), the per-ticket ceiling, and the night's review and fix once; it says this is a cap, not an estimate. `flow.ticket_runs` counts the runs beside `FixBudget`. With past nights the output is unchanged. Prep gives a first night the cap times the set's size (#295).

## 0.9.12

- `night-flow review` on a night with nothing merged prints one line, starts no agent and exits 0, as the night's own end already skips the review then. The morning skill says a report without `## Review` is normal when nothing merged, and runs `night-flow review` only when something merged (#292).

## 0.9.11

- `night-flow config` ends with the lockfiles git tracks below the repo's root, one line per folder with its lockfiles and their install (`api: requirements.txt -> python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`), from the same `LOCKFILES` list `setup` uses at the root, so a Python package in a subfolder is found too. Root lockfiles aren't repeated there. The prep skill reads those lines to propose a monorepo `setup` and has no lockfile list of its own (#294).

## 0.9.10

- `check` and `start` warn when a workflow that counts as CI on a night runs only for some files: every trigger of it that covers the night (`pull_request` into `night/**`, or `push` to `ticket/**`) has a `paths:` or `paths-ignore:` filter. The WARNING names the file and says a ticket that changes none of those files gets no check and stops after its agents have run. It warns, never stops (#293).

## 0.9.9

- `patch_all` is gone from `fakes.py`. Modules call the functions many of them use through the module that owns them (`process.run`, `process.try_run`, `process.now`, `process.pause`, `process.clock`, `process.run_command`, `worktrees.repo_top`, `worktrees.need_repo`, `worktrees.close_worktree`, `agent_processes.alive`, `nights.night_running`, `nights.state_root`, `nights.repo_name`, `settings.load_config`), so a test patches each one once, there; a new test fails if a module imports one of them by name again. `nights.nights` is now `nights.night_names`, so `nf.nights` is the module. The config and start tests answer the ruleset through `FakeGitHub` instead of patching `ruleset_checks`. No behaviour change (#340).

## 0.9.8

- Parts get what they use, not the whole Night. `Night` only builds its parts (`Night.open`, through `build_parts`), runs `flow.run`, and ends the night on Ctrl+C, a lost network or a crash; `Night.signed`, `Night.halted`, `Night.record`, `Night.too_late` and the `tickets` property are gone, and the ticket records are one `Tickets` made once. Each part's constructor takes only what it reads: `say.py` (`Say`: log, note, warn and the `NightLog` events), `night_stops.py` (`NightStops`: a ticket's stop, the night's stop, the Ctrl+C `stopping()` check), `night_open.py` (`NightOpen`: the preflight, the night branch and the queue's snapshot, protection's checks, the failures before tonight), `board.py` (`Board`: the live board and its heartbeat) and `end_report.py` (`EndReport`: the night branch's state, the report and the exit code) are new; `AgentRunner`, `ClaudeLaunch`, `Queue`, `Shipper`, `TicketFiles`, `Cleanup` and `Flow` take their parts and a settings slice (`NightOf`, `RunnerOf`, `QueueOf`, `FlowParts`). The snapshot goes to `write_ticket` and `clear_labels` as an argument; `too_late` lives in `process.py`. The tests build the part they test through `fakes.parts`, `night_of`, `agent_runner` and `night_stops` instead of overwriting a Night's fields; `bare_night` is gone, `patch_all` stays only for names several modules import (`run`, `try_run`, the clock, the CLI's checks); the board's tests are in `test_board.py`, and `test_night_open.py` and `test_end_report.py` are new. No behaviour change (#332).

## 0.9.7

- One agent run module, `agent_run.py`, from `agents.py` (`Runner`, `agent_cmd`, the usage and budget parsing) and `night_agents.py` (`AgentRunner`), which are gone. `AgentRunner.ask(ticket, prompt, kind, schema, cfg, trying)` runs one agent: its command, its run file, the usage-limit waits, the one retry, the budget and credit checks. It starts the process through a launch, `launch(AgentCommand, worktree)`, which returns a `Ran` (what the run printed, its exit code and wall time): `ClaudeLaunch` is the real one (the temp folder, the run mark, the process group, what the run left running, and `agents`, the running ones for the board and Ctrl+C); the tests' `FakeLaunch` in `fakes.py` scripts the agents' answers. The board's try label is a `trying` argument of `run_step` instead of `view.thread.trying`. `agent_step.run_step` takes the known failures as `known`, calls `protected_lines.broken` itself, and holds the night's agent rules and the follow-up helpers; `Shared`, `AgentRunner.claude`, `AgentRunner.broken` and `retry_pause` are gone. `claude_signed_in` lives in `preflight.py`. No test sets `runner.claude` or `runner.broken`: they run on the fake launch, and the agent-run tests are in `test_agent_run.py`. GLOSSARY.md gains **agent run**. No behaviour change (#331).

## 0.9.6

- One place turns any ending into one stop: `stops.py` holds the exceptions (from `errors.py`, now gone), `Reason`, `reason_of` and `crash` (from `kinds.py`, which keeps only the kind lists), and `stop_of(exception, stopping)`, which returns the Reason a ticket, the night's review or its fix stops with, or None once Ctrl+C is stopping the night. Every stop travels as `TicketStop(reason)` or `NightStop(reason)`: flow's private `Stop` and `go_on` are gone, and `Flow.ticket` raises instead of recording. The queue records a ticket's ending in one method, `Queue.stop`, instead of four handlers. `Night.skip`, `Night.stop_night`, `Tickets.stopped`, `Tickets.stop_night` and `NightLog`'s `stopped` and `night_stopped` take a Reason, so no `getattr(reason, "kind", …)` is left. The night review and its fix keep a stop's kind: fix.json gains `kind` beside `reason`. Three small changes at the edges: after Ctrl+C a flow stop is dropped like every other stop instead of being recorded; a network error in the night fix reads `network error: …` in fix.json, as a ticket's does, instead of `error: …`; fix.json's new `kind`. The stop tests are in `test_stops.py` (#330).

## 0.9.5

- The night folder has one owner, `night_folder.py` (was `nightfiles.py`): `NightFolder` names every path in it (worktrees, temp folders, run files, results, snapshot, review, fix, follow-ups, known failures, night.log, the report and its page) and reads and writes its record files. night.log's machine-read lines each have one named writer on `NightLog` (`started`, `merged`, `stopped`, `night_stopped`, `run_started`, `run_cost`, `reviewing`, `fixing`, `fix_merged`; any other line is a `note`), which the Night, the queue, the flow and the agent runner write through, and readers that return small typed events (`event`, `spans`, `labels_of`, `stop_line`, `timeline`); the heartbeat's lines come from `doing_line`. The lines keep their exact text, so past nights still read. `STOP_LINES` is defined once; the board's reason-line cap is `REASON_LINES`. `night_folders.py` is `nights.py` and reads results through `Tickets.read`. The follow-up helpers moved to `agent_step.py`. `fakes.night_state` and the report and gap tests write night.log through the writers; the night folder's tests are in `test_night_folder.py` and `test_nights.py`. GLOSSARY.md gains **night folder**. No behaviour change (#329).

## 0.9.4

- One CI wait module, `ci_wait.py`, takes a ticket's PR from open to merged, or to the reason it can't be. It holds the look loop, the decision table (from `shipping.py`), the re-run, the merge with `MergeMethods` and its method fallback, the issue-edited check and network drops. It gets only what it uses: the PR (`WaitPr`: its URL, issue number and snapshot hash), the gates (`Gates`: the checks, `no_ci_wait` and the merge methods), the night's own heads, GitHub, a clock, a `Tell` of callbacks (note, log, board line, outside checks) and a stopping check, not the whole Night. It returns one typed result: `Merged`, `Conflict`, `Red` (with the failed checks) or `Stop` (with a Reason); the flow calls it once per try and branches on that, with no string or tuple dispatch. Its state is one `Watch` instead of a 12-key dict. `FixBudget` moved into the flow; `Shipper` keeps the git side (rebase, push, PR, failed logs, merged worktree); `shipping.py` is gone. The tests have a fake clock (`FakeClock` in `fakes.py`) that jumps on sleep, and the CI-wait tests moved to `test_ci_wait.py` on the fake GitHub and fake clock. GLOSSARY.md gains **CI wait**. No behaviour change (#328).

## 0.9.3

- One GitHub seam, two adapters. `GitHub` runs `gh` itself (`gh`, `json`, `quiet`, with its rate-limit waits and retries); the free functions `gh`, `gh_json` and `gh_quiet` and the `PLAIN` default are gone. Every caller takes a `GitHub`: `cli.command` builds one and passes it to each command, `repo_name` and `state_root` take it, and the preflight's and the repo facts' `github` is required. The tests have one in-memory GitHub, `FakeGitHub` in `fakes.py`, that answers by the start of a call's args and records what was sent (`calls`, `once`, `sent`); no test patches `gh` any more, and the tests that moved to it left `test_night_flow.py` for their module's own file (`test_flow.py`, `test_night.py`, `test_preflight.py`, `test_settings.py`, `test_github.py` and others). No behaviour change (#327).

## 0.9.2

Agents can't weaken tests: four guards, each in its step's verify (#321).

- **The test writer commits only test files.** A commit that touches a file whose path doesn't say it holds tests stops the ticket (`tests-changed`), naming the files; before, a stub or source edit became guarded and stopped the build. Test support counts as tests: `conftest.py`, a Playwright, Vitest, Jest or Cypress config, and the `cypress/`, `fixtures/`, `__fixtures__/` and `__mocks__/` folders. The test-path rule is one function, `is_test`, shared with the test guard, the fix steps' check and the report's "changed existing tests".
- **No test writer for an all-by-hand ticket.** When the ticket file marks every acceptance criterion by hand, the script skips the test writer (no agent run) and writes the no-test-writer handoff, note and record a `no-tests` answer used to get. night.log says `test writer skipped: every acceptance criterion is by hand`; the report says `no automated tests: criteria are by hand; the test writer was skipped`.
- **A no-tests answer is never believed.** A test writer runs only when a criterion isn't by hand, so its `no-tests` answer stops the ticket: as `tests-changed` when it committed (what it committed would have reached the build unguarded), else as a question, as before. Its verify no longer reads the worktree's ticket file, which an agent could rewrite.
- **Fix steps may not change the tests they found.** The CI fix, the review fix and the night fix stop (`tests-changed`) when their commits change or delete a test file that was there before the ticket's own work began (where its branch meets the night branch, after a rebase too) or, for the night fix, before the night (its start tag), or touch `.github/workflows/`. Tests the ticket or night added itself they may fix, and new ones add; the test writer's lines stay guarded as before. Before, only those lines were guarded, so a fix that skipped, loosened or deleted another test merged once CI was green. The ticket record gains `start`, the ref its work branched from. The three skills say the rule in one line each. A test moved unchanged by a fix step stops too: it shows as a deleted test.

## 0.9.1

- When a workflow's `pull_request` trigger has a branch filter that leaves out night PRs (`branches: [main]`, or a `branches-ignore:` pattern that matches `night/**`), `night-flow check` and `start` name that file and the one-line edit (add `'night/**'` to its `branches:`, or remove the pattern), instead of saying to add a workflow; prep shows that edit, not a new `ci.yml`. A repo with no `pull_request` trigger keeps the old line (#291). The root README's requirements name the GitHub Actions workflow a night needs (#297).

## 0.9.0

The readable-script series (#301) is done: night-flow reads like a story, with no change to what a night does but one: the ticket review's tidy now undoes what its test run rewrote after every run, also one that stopped or committed (before, only after a clean one); the ticket stops the same way either way.

- **The series, 0.8.3 to 0.9.0.** A glossary and coding standards, with ruff checking module docstrings and function size (0.8.3). The core and workspace modules split by job (0.8.4). The step shape: a shared runner and the test writer as the first step (0.8.5), then the build, ticket review and review fix (0.8.6), the CI fix and rebase, with their prompts moved into skills (0.8.7), and the night review and night fix, which ended the role if-chain (0.8.8). `Night` without mixins, and the ticket record every step takes (0.8.9). The CI wait surviving a network drop (0.8.10). The flow module, with the old build and end modules gone (0.8.11).
- **No readability exceptions left.** Every function is under ruff's caps; the `# noqa` list for C901 and PLR09xx is empty. Long functions were split: `wait_step` (into `wait_ended`, `gating`, `red`, `not_red`, `stalled`), `render_report`, `md_html`, `command` (one function per command), and the guard hook's `_segment_reason` and `pushes_to`. Long argument lists became small records: `WaitRules` (what a CI wait goes by), `Shared` (what the shared checks take from the night), `NightStart` (how a start of a night goes) and `PreflightOf` (what the preflight checks). The board's head carries its settings; a report card finds the repo and labels itself; the agent runner looks up its retry pause and signed-in check when it calls them.
- **Step, not role.** "Role" no longer names a step in code or docs: a step's run name is `RUN` (was `ROLE`), and `text.step_name` replaced `text.role`. The follow-ups file keeps its `role` field, so older nights still read the same.
- **Leftovers folded in.** The ticket review's undo of what its test run rewrote moved to its tidy, shared with the night review (`undo_rewrites`). The build, CI fix and night fix share one verify (`done_means_committed`). The #136 check (a "fixed" finding needs a real change) moved into the night fix step as `night_fix.fixed`. The night fix gets the test writers' lines once (`tests`), not also as a brief fact. The queue gets the agent runner in its constructor and the ticket's story from the flow, instead of reaching for both through the night. The CI wait, its look and the merge take the ticket record instead of a loose PR and number.

## 0.8.11

- One flow module, `flow.py`, tells the night as a story and holds every decision in it: open the night; per ticket open → test writer (unless its tests are off) → build → ticket review and one fix try → push → the CI wait (merge, rebase on conflict, CI fix on red) → close; then the night review → night fix; then cleanup and the report. The old build and end modules (`night_build.py`, `night_end.py`) are gone: the flow took their decisions and `Shipper.ship`, `rebase`, `fix_ci`, `wait` and `look`; the handoff files went to `ticket_files.py` (`TicketFiles`), the end-of-night chores to `cleanup.py` (`Cleanup`). `Shipper` only acts and reports (push, PR, a look at the checks, the merge); `Night.finish` became `Flow.end` and `Night.report`. No behaviour change (#309).

## 0.8.10

- A network drop while a PR waits on CI (a closed lid, a lost connection) no longer stops its ticket: each look of the CI wait (`gh pr view`, its decision, and its re-run or merge call) is one unit, and one that still fails on the network after its tries is undone, logged and shown as "waiting for GitHub", then looked at again after a poll. Only the CI timeout stops the ticket (`slow-ci`). A merge call that fails on the network is no longer reported as a refused merge: the next look sees whether it went through (#290).

## 0.8.9

- `Night` has no mixins: it keeps the night's state (log, notes, records, stops, Ctrl+C, a crash) and holds its parts as plain objects, each with every field set in its constructor: `runner` (AgentRunner: each `claude -p`, its temp folder, usage-limit waits), `queue` (Queue: which tickets start, their machine slots), `shipper` (Shipper: push, CI wait, fixes, merge), `builder` (TicketBuilder: one ticket to its PR) and `end` (NightEnd: the night's review, its fix and cleanup). No field is asked for with `hasattr` or `getattr` any more. Every step, and the shared runner, takes a `Ticket` record (number, worktree, branch, PR; in the glossary) instead of loose arguments, and so does `Shipper.ship`; the live view's ticket row is now `BoardTicket`. No behaviour change (#308).

## 0.8.8

- The night review and night fix agents are steps in `steps/` (`night_review`, `night_fix`), each with its brief, its answer schema and its verify, out of the role if-chain and the night-end code. Every agent now runs as a step, so the role if-chain (`run_role`, `role_problem`, `Night.role`) is gone. A brief can name what its skill runs on (`on`): the night's steps run theirs on the night's date. Each verify has direct tests. No behaviour change (#307).

## 0.8.7

- The CI fix and rebase agents are steps in `steps/` (`ci_fix`, `rebase`), each with its brief, its answer schema and its verify, out of the role if-chain. Their prompts moved from Python into their own skills, `ci-fix` and `rebase`. The CI fix is its own step, apart from the review fix. Every step now has a `tidy`, run after its agent and before any check (in the glossary): only the rebase's does something, aborting a rebase its agent left unfinished. Each verify has direct tests. No behaviour change (#306).

## 0.8.6

- The build, ticket review and review fix agents are steps in `steps/`, each with its brief, its answer schema and its verify, out of the role if-chain. The review fix's prompt moved from Python into its own skill, `review-fix`. The check for changes left uncommitted is the test writer's own verify, the only step that had it, and each step names the kind of its stop. Each verify has direct tests. No behaviour change (#305).

## 0.8.5

- The step shape, on the test writer: a shared runner (`agent_step.py`) runs a step's agent and checks its work, and the test writer is the first step in the new `steps/` folder, with its brief, its answer schema and its verify, out of the role if-chain. Its verify has direct tests. The board's `Step` is now `Doing`, so "step" means one thing. No behaviour change (#304).

## 0.8.4

- The core module holds only the shared constants; errors, running commands and short text each have their own module. The workspace module is split into worktrees, the test guard (`protected_lines`), the night folders and the agent processes. Their tests moved out of the big test file into a test file per module, beside a small `fakes.py` of shared test helpers. No behaviour change (#303).

## 0.8.3

- A glossary (`GLOSSARY.md`) and coding standards (`CODING-STANDARDS.md`) sit beside the principles. ruff now wants a docstring on every module and caps a function's statements, branches, complexity and arguments; today's functions over a cap are listed by a `noqa` on their `def` line. No behaviour change (#302).

## 0.8.1

- CI is the judge: every night agent runs fast checks only (lint, types, the unit tests for the files it touched), a rule all agents now share. No prompt or skill asks for e2e or the full suite any more, and the test writer only writes its tests: it doesn't run, fix or judge them (#289).

## 0.8.0

Sums up 0.7.1–0.7.25; each line's details are in its own entry below.

- A night needs CI that runs on its PRs: the no-CI path and `gates` go, prep shows a short workflow to add instead (0.7.8, 0.7.14).
- Seven settings go (`attribution`, `label`, `portEnv`, `ticketReview`, `copyFiles`, `deadline`, `cap`): 3 tickets run at once, every ticket is reviewed, agents get no ports, and git-ignored `.env*` files are copied into each worktree (0.7.12).
- Build agents run only the fast tests near their change; e2e and the full suite are left to CI (0.7.2). Known failures come from the default branch's last CI run, not a local test run (0.7.17).
- Prep is shorter: no `cap`, no ports, and its cost line comes from `night-flow cost`, what the last 3 nights cost (0.7.14).
- The night holds up better: network errors get retries (0.7.20), an out-of-credit API key stops the night at once (0.7.18), and a merge is recorded as soon as it's seen (0.7.22).
- Tickets the build agent marks partial stay open (0.7.16); follow-ups a later agent resolved are dropped (0.7.13); the ticket review gets doc lines naming removed code (0.7.19), and the night review proves each item it marks covered (0.7.21).
- The live board takes the whole terminal (0.7.25).

## 0.7.25

- In a terminal the live board takes the whole screen, as an app does: it switches to the terminal's alternate screen and draws from the top, with the lines from before the night started (baseline tests, warnings) at its top and the latest log lines under them. Night end and Ctrl+C give the old screen back and print the end summary below the old output. Piped output is unchanged (#245).

## 0.7.24

- A Python repo with only `requirements*.txt` and a `tests/` (or `test/`) folder holding `test_*.py` or `*_test.py` files gets pytest in its detected venv setup, so build agents can run its fast tests without a pytest config (#240).

## 0.7.22

- A ticket's merge is recorded when its CI wait sees it: the merge is logged, its issue closed and the board updated at once, not after a machine slot frees (up to a solo ticket's whole build). Only a CI fix or a rebase waits for the machine, and the report times the ticket to its merge (#246).

## 0.7.21

- The night review names, for each reader it marks covered and each finding it calls fixed, the `file:line` that shows it; the report's Covered section shows that proof, and an item without one is reported as open and goes to the review's fix as a finding (#260).

## 0.7.20

- A short network drop doesn't end the night: `gh`, `git fetch`, `git push` and `git ls-remote` get 3 tries on a network error (DNS, a refused or reset connection, a timeout, a GitHub 5xx), 5 then 10 seconds apart. One that still fails stops only its ticket, with the command in the reason; when nothing else runs, the night is left as Ctrl+C leaves it, and `night-flow start --resume` continues it (#237).

## 0.7.19

- The ticket review gets the Markdown doc lines that still name something the ticket's change removed from the code (a token of 4+ characters no code in the repo uses any more; CHANGELOG files left out), in `.night-flow/stale-docs.md`, and reports each as a finding (#259).

## 0.7.18

- An agent run refused because the API key has no credit left ("Credit balance is too low") stops the night at once, with a reason that says to add credit: no second try, and no further ticket starts (#241).

## 0.7.17

- Before the first ticket, the night reads the default branch's latest completed CI run and lists the checks that failed in it; every agent's prompt (ticket agents, the ticket review, the night review and their fixes) names them once as already failing before tonight, and each worktree gets them in `.night-flow/already-failing.md`. A green last run lists nothing. No test command runs on the laptop for this (#254).

## 0.7.16

- A ticket the build agent marks `partial` (with what is left) closes nothing: its PR body says `Part of #N` and keeps no closing keyword, its issue stays open after the merge with a comment saying why, and the report lists it as merged with "issue still open" and the reason (#251).

## 0.7.15

- After a ticket-review fix, the PR body matches the fixed code: the fix agent updates `.night-flow/pr.md` when its fix changes what the body says (#250).

## 0.7.14

- Prep decides no `cap` and shows no worst-case cost: its start line is plain `night-flow start`, and its cost line is the likely cost from `night-flow cost`, a new command printing what this repo's last 3 finished nights cost (nothing when there are none, and then prep gives no cost line). With no CI on night PRs, prep stops and shows one short workflow to add instead of planning a night. Prep no longer mentions ports (#264).

## 0.7.13

- A follow-up a later agent's change addressed the same night is no longer listed: each agent sees the open follow-ups in `.night-flow/follow-ups.md` and names those it resolved in `resolved` (#249).

## 0.7.12

- Seven settings go: `attribution`, `label`, `portEnv`, `ticketReview`, `copyFiles`, `deadline` and `cap`. A per-repo file that still has one stops `config`, `check` and `start` with a line saying what to do instead. Tickets run 3 at once (`start --cap N` changes it for one night); the night's label is always `night-flow:tonight`; every ticket is reviewed; every git-ignored `.env*` file in the checkout is copied into each ticket's worktree; what night-flow posts ends with its own line, and nothing reads AGENTS.md or CLAUDE.md for one; agents get no ports of their own, and the e2e fixed-port check and its warnings go. Settings left: `model`, `maxBudgetUsd`, `maxFixTries`, `setup` and `requiredChecks` (#263).

## 0.7.11

- A required check that failed once and passed on night-flow's automatic re-run is no longer a "CI went red" gap in the report; the re-run stays a note on its ticket. A red that stayed red, or needed a fix try, still is (#248).

## 0.7.9

- Each run file under runs/ records `wall_ms`, the run's wall time night-flow measured, beside the agent's own `duration_ms`, which can be far off (#256).

## 0.7.8

- A night needs CI that runs on its PRs (a `pull_request` trigger covering PRs into `night/**`, or a `push` trigger covering `ticket/**`): without one, `check` and `start` stop with one line saying to add a workflow that runs on pull requests. The no-CI path goes: no tests run on this machine before a merge or before the first ticket, a PR that gets no check stops its ticket, and `gates` is no longer a setting (put the check in CI) (#262).

## 0.7.7

- The night's report no longer lists the night's own commits with a subject over 70 characters as a person's: their full subject is rebuilt from GitHub's cut headline and body (#247).

## 0.7.6

- The ticket skill has two rules: a removal also updates the docs and tests that name it and tests that it's gone; a bug that won't reproduce is still traced in the code, not only instrumented (#261).

## 0.7.5

- The test writer extends an existing test that covers a criterion's area instead of adding a near-copy; the PR lists it under "Changed existing tests", and the guard protects only the lines it added (#253).

## 0.7.4

- The ticket review reviews the code only; the build agent writes the PR text by the repo's PR rules (#255).

## 0.7.3

- A workflow whose `push` trigger covers `ticket/**` branches (no `branches` filter, or one that matches, and no `branches-ignore` that excludes them) counts as CI, like one whose `pull_request` trigger covers PRs into `night/**`; `check` and `start` name the workflows that count (#238).

## 0.7.2

- A ticket's build agent runs the acceptance checks and the fast tests near its change, plus any named check CI can't run; e2e and the full suite are left to CI (#258).

## 0.7.1

- Every night agent's prompt says which repo rules apply at night: the repo's checks and coding rules, not its PR procedure (assets branches, PR monitors, claiming, attribution lines), which night-flow does itself, so a PR body ends with night-flow's attribution line only (#257).

## 0.7.0

Sums up 0.6.1–0.6.7, the fixes from 0.6.0's fresh-user review; each line's details are in its own entry below.

- Gate, setup and test commands run with no stdin, stop after 30 minutes, and every command and agent run gets `CI=1`, so a watch-mode test runner can't hold the night (0.6.3).
- A repo whose workflows skip PRs into `night/**` takes the no-CI path from the start (0.6.6).
- A port fixed in the Playwright or Cypress config is checked before each ticket; while it is taken, the ticket stops before any agent (0.6.5).
- A `requirements*.txt` repo that tests with pytest gets pytest in its venv (0.6.1).
- `night-flow report` and the morning say whether an unfinished night is still running or was cut off (0.6.2).
- The report's gaps leave out what the night handled: a not-mergeable refusal it rebased, and the laptop warning (0.6.4).
- The stop label is `night-flow:stopped`; cleanup moves issues off the old `night-flow-stopped` (0.6.7).

## 0.6.7

- The stop label is `night-flow:stopped`, like night-flow's other labels; a night's cleanup moves issues off the old `night-flow-stopped` and deletes it. The review fix branch keeps its name, outside `night/**` rulesets (#228).

## 0.6.6

- A repo whose workflows don't run on pull requests into `night/**` takes the no-CI path from the start, like a repo with no workflow: the tests run on this machine decide merges, a PR doesn't wait 5 minutes for checks that never come, and with nothing to run `check` and `start` stop before any agent (#222).

## 0.6.5

- A port written into the repo's Playwright or Cypress config is checked before each ticket: while something listens on it, such as the owner's own dev server, the ticket stops before its agents run, and `check` and `start` warn about it. A command that ran over no longer waits on a server that left its process group (#226).

## 0.6.4

- The report's gaps leave out what the night handled: a "not mergeable" merge refusal, which the night rebases (its conflict lines stay), and the laptop warning, which is advice (#227).

## 0.6.3

- Gate, setup and test commands run with no stdin and stop after 30 minutes, stopping only their ticket, and every command and agent run gets `CI=1`: a test runner in watch mode no longer holds the night (#223).

## 0.6.2

- The morning handles a night that hasn't ended: `night-flow report` says first whether it is still running (wait) or was cut off (and whether `night-flow start --resume` continues it), and `/night-flow:morning` acts on that (#225).

## 0.6.1

- A `requirements*.txt` repo whose tests run with pytest gets pytest in its venv, so the baseline no longer fails at start (#224).

## 0.6.0

Sums up 0.5.1–0.5.11, the simplify plan (#197); each line's details are in its own entry below.

- Settings come from one per-repo file under `~/.night-flow/`, written by prep or `night-flow config set`; a committed `.night-flow.json` or the laptop-wide file is ignored with a warning. Six settings are gone (`testWriter`, `maxTicketFixes`, `models`, `assetsBranch`, `calmCheck`, `calmWaitMinutes`), and a file that still holds one stops with what to do instead (0.5.4, 0.5.7).
- One preflight for `check` and `start`, and `check` does prep's machine checks (short command, `gh` sign-in, CI count, token line) and creates the night's label, so prep runs one command (0.5.8, 0.5.10).
- A solo ticket starts as soon as no other ticket is in flight: no calm-machine wait (0.5.2).
- No assets branch: night-flow pushes only `night/*` and `ticket/*`; a ticket's images stay in the night folder, linked from the report page (0.5.3).
- `start` deletes finished nights beyond the last 5; the morning skill no longer cleans (0.5.9).
- The rules every night agent shares are added once to each prompt; docs say each fact once; code for nights before 0.4.18 and one-use path aliases are gone (0.5.6, 0.5.11, 0.5.5, 0.5.1).

## 0.5.11

- Docs say each fact once: the root README links to how a PR merges instead of repeating it, "no ruleset, no repo setting, no file in the repo" lives in PRINCIPLES (the README and prep link to it), "Before the night" points to `night-flow check`, and the live-board paragraph is gone (#209).

## 0.5.10

- `night-flow check` does prep's machine checks: a line each for the short command on your terminal's PATH, `gh` sign-in, the CI count and the claude token, with a warning or stop that says what to do. A signed-out `gh` stops `check` and `start` before any other GitHub call. The preflight creates the night's label, so prep runs `night-flow check` once and no longer creates that label, re-checks the attribution or works out memory: `cap` stays 2 unless a ticket runs e2e or a heavy build (#206).

## 0.5.9

- `night-flow start` deletes old nights itself: before a new night, the finished nights beyond the 5 most recent go, but never one with no report (running or resumable), one a night-flow runs now, or one whose morning hasn't run. The morning skill no longer runs `night-flow clean`; it still works by hand (#207).

## 0.5.8

- One preflight for `night-flow check` and `night-flow start`: both print the same `STOP:` and `WARNING:` lines for the same repo, and `start` exits on any stop before a ticket runs. The assigned-to-someone-else warning comes once, from there, and `start` now also warns about an ignored settings file (#205).

## 0.5.7

- Three settings go: `testWriter` (the test writer always runs; the `night-flow:tests-off` label still skips it for one ticket), `maxTicketFixes` (a ticket's fix runs in all are twice `maxFixTries`) and `models` (every agent runs on `model`; the `night-flow:model-sonnet` label still runs a ticket's test writer and implementer on Sonnet). A per-repo file that still holds a dropped key (these three, `assetsBranch`, `calmCheck` or `calmWaitMinutes`) stops `config`, `check` and `start` with a line that says what to do instead; `night-flow config set <key> null` removes it (#204).

## 0.5.6

- The rules every night agent shares (read the ticket from `.night-flow/`, never GitHub; tests already failing before tonight aren't yours; `$TMPDIR` and cleanup; follow-ups) are added once by the script to each agent's prompt. The five night skills no longer repeat them (#208).

## 0.5.5

- No more code for nights from before 0.4.18: the report no longer guesses a stop's or a log line's kind from its words, reads no integer `noCi`, and `start --new` gets no special message. An old night still renders: a stop without a kind goes under "stop", an untagged log line is no gap (#200).

## 0.5.4

- Settings come from one file: `~/.night-flow/<owner>-<repo>/config.json`, which prep and `night-flow config set` write, on top of the defaults and what night-flow detects; `--cap` still wins. A committed `.night-flow.json` and the laptop-wide `~/.night-flow/config.json` are no longer read: `night-flow config` and `night-flow check` warn about each by name and say how to move its keys (#203).

## 0.5.3

- A ticket's images stay in the night folder (`images/<n>/`): the night's report page links them and the ticket PR lists their names. night-flow pushes only `night/*` and `ticket/*` branches: no assets branch, no `assetsBranch` setting, no image size or type limit, no `images` gap. `night-flow clean` keeps the images with the page (#202).

## 0.5.2

- A `night-flow:solo` ticket starts as soon as no other ticket is in flight: no calm-machine wait or load sampling, no timing note in its PR or the report. The `calmCheck` and `calmWaitMinutes` settings are gone (#201).

## 0.5.1

- The core module's one-use aliases of handoff file names are gone; callers name the handoff file directly. No change to what a night does (#199).

## 0.5.0

Sums up 0.4.12–0.4.43; each line's details are in its own entry below.

- One check before the night: `night-flow start` refuses to start when `claude` is signed out, `gh` is too old, or a rule blocks the night's merges; `night-flow check` gives the same lines, and prep runs it. The default branch's tests run first, so what already fails there isn't blamed on an agent (0.4.27).
- Each ticket gets its own free port (`PORT`), its own `.venv`, and the git-ignored files listed in `copyFiles` (0.4.28, 0.4.29).
- Shipping is a decision table with one fix budget per ticket (`maxTicketFixes`); a PR waiting on CI frees its slot, and by default only GitHub Actions checks gate a merge (0.4.24).
- One module per agent role, one test-guard rule for all, and a `test-wrong` answer when a test contradicts the ticket (0.4.23). Reviews follow a changed contract to every caller (0.4.12).
- A ticket's status has one owner; each `start` is a new night, and `start --resume` continues a cut-off one (0.4.20). A stopped ticket is cleaned up at the end of the night, so the next night redoes it (0.4.21).
- A person's change during a night stops only the ticket it touches (0.4.25). A night's labels don't outlive it (0.4.22).
- Every stop carries its kind, and the report's Gaps read it (0.4.18).
- Each night gets a self-contained `report.html`; `/night-flow:morning` adds its notes and checks each risk flag before listing it (0.4.33, 0.4.14).
- Agents list `followUps` outside their ticket instead of doing them, and morning offers to file them (0.4.32).
- Everything night-flow posts is signed with the repo's attribution line; the ticket review checks the PR body against the repo's template (0.4.31).
- The report and morning say when a night branch isn't on the default branch yet (0.4.30).
- The guard hook's night rules hold only in a night, and it protects the repo's default branch, not only `main` (0.4.34, 0.4.42).
- Fixes from the 0.5.0 smoke night and fresh-user review: a PR conflict takes one rebase try, so the rebase agent runs with `maxFixTries` 1 (0.4.35); the night's own rebase-merged commits aren't a person's, and a stop deletes its branch after its worktree (0.4.36); only `.github/workflows/` files count as CI (0.4.37); a ticket assigned to the owner runs (0.4.38); tests that already fail on the default branch stop the night before any agent (0.4.39); a failed `claude` run is retried once, then stops only its ticket (0.4.40); each `portEnv` variable gets its own port, and branch protection patterns match as GitHub does (0.4.41); a Mac with a battery gets a lid-and-charger warning, and prep handles monorepos and API-key billing (0.4.42); a "not mergeable" refusal right after another ticket merges rebases the ticket instead of stopping it (0.4.43).
- Prep says what keeps the machine awake, gives a cost ceiling, and checks the short command is on PATH (0.4.15, 0.4.16).
- The script is a package, `bin/nightflow/`, one file per part; `PRINCIPLES.md` holds what every change keeps (0.4.26, 0.4.17, 0.4.19, 0.4.13).

## 0.4.43

- A merge GitHub refuses as not mergeable ("the merge commit cannot be cleanly created"), which happens when another ticket merged seconds before, is a conflict: the ticket rebases within its rebase tries instead of stopping as unmerged. A stop reason cut for length starts at a whole word, marked with "…" (#196).

## 0.4.42

- On a Mac with a battery, `check` and `start` warn: keep the lid open and the charger in. The README no longer lists a closed lid as something `--resume` recovers from, and says `night-flow start --resume` continues a stopped night (#185).
- The guard protects the repo's default branch (from `origin/HEAD`; main and master when git doesn't say), not only `main`, for merges and force pushes; prep's push rule uses the same. `assetsBranch` may not be master or the default branch: `check` and `start` stop on it (#185).
- Prep: lockfiles below the root get a proposed `setup` for a monorepo; with an API key it says every run bills the API instead of the `setup-token` line; an issue is split into sub-issues of the original, with the candidates' labels. Morning offers to reopen a dropped night's merged tickets (#185).

## 0.4.41

- Each `portEnv` variable gets a free port of its own, the same for every run in that worktree: `WEB_PORT` and `API_PORT` no longer share one (#184).
- Classic branch protection patterns match as GitHub does, `*` stopping at a slash: a `*` rule with a required review no longer stops a night; a `night/*` rule still does (#184).

## 0.4.40

- A `claude -p` run that fails (output that isn't JSON, or an error that isn't a budget or usage limit) runs once more after a minute. A second failure stops only that ticket (gap kind `agent-error`) and the night goes on; when `claude auth status` says it is signed out, the night still stops. Before, one network blip ended a night (#183).

## 0.4.39

- When the tests run here decide merges (the `gates`, or the repo's own test command in a repo with no CI), a `setup` or test that already fails on the default branch stops the night before any agent runs, naming the command and its last lines. `night-flow check` says so in one line and stays fast: it doesn't run them. Before, every ticket ran fully, then a fix run, then stopped at its merge (#181).
- A `pyproject.toml` repo's `setup` installs its `dev` extra (`pip install -e '.[dev]'`), or adds `pytest` when pytest runs its tests: `pip install -e .` alone left the test runner out (#181).

## 0.4.38

- A ticket assigned only to the signed-in user runs: solo developers who assign issues to themselves no longer get a night where nothing starts. One assigned to someone else still waits, and the warning now says so: `#4 won't start: assigned to x`. Prep's final list shows each ticket's assignees (#182).

## 0.4.37

- CI counts only workflow files under `.github/workflows/`, in `check`, `start` and prep. GitHub's own workflows (Dependabot updates, Pages, Copilot review) are listed by the API but never run a PR's checks, so a repo with only those and no test command now stops before any agent runs, and gets the short no-CI wait (#180).

## 0.4.36

- The night's own rebase-merged commits no longer show as a person's: a rebase merge makes the merging user the committer, so commits whose author time and subject match a commit of a merged ticket PR or the review's fix PR count as the night's own. A person's push still shows (#179).
- Undoing a stopped ticket closes its PR without `--delete-branch` (gh failed deleting the local branch the ticket's worktree still had checked out, and the report filed it as a GitHub error); the remote branch is deleted with git, then the worktree is closed, then the local branch (#179).

## 0.4.35

- A PR conflict takes one rebase try, not two: the rebase agent's own run is the try, and only a conflict the local rebase clears without the agent takes one on its own. With `maxFixTries` 1 the rebase agent now runs (#178).

## 0.4.34

- The guard hook's night rules (no `git reset --hard`, no merging or pulling main, no `gh pr merge --admin`, no force push to main or `night/*`) hold only in a night: for an agent night-flow started, or inside a night's worktree. Every other session, in any repo, is left alone. Prep's rule against pushing to the default branch is unchanged (#122).

## 0.4.33

- Each night gets `report.html` beside `report.md`: one self-contained page (no JavaScript, nothing loaded from outside, light and dark, fits a phone) with the counts, a card per ticket with each step's time and cost and its stop reason in full, a timeline, the night review and its fix, follow-ups, gaps and links to the raw files. Step times come from `night.log`, which now logs each agent run's start, never from a run file's `duration_ms`. `/night-flow:morning` offers to open it and adds its own notes (`morning.md`) and risk split to it; `night-flow clean` keeps both. The end of a night never prints the full report, piped either: the box on a terminal, then where the page and `report.md` are (#110).

## 0.4.32

- Agents list what they find outside their ticket (a bug elsewhere, a missing test, a cleanup) as `followUps`, each a title and one line, instead of doing it. The report and the end box list them, the same title once with every ticket that found it, and `/night-flow:morning` offers to file each as an issue (#118).

## 0.4.31

- Every comment and PR body night-flow posts says it is from night-flow and ends with the repo's attribution line: from its `AGENTS.md` or `CLAUDE.md` when they ask agents to sign with a line, else the new `attribution` setting, else night-flow's own. Prep checks it. The ticket review checks `.night-flow/pr.md` against the repo's PR template and rules, and a missing required section is a finding (#119).

## 0.4.30

- The report's first line and the end box say whether the night branch is on the default branch yet, with its PR once one is open: a merged ticket's issue closes, but its code isn't on the default branch until then. `night-flow start` and `night-flow check` warn once for each earlier night branch that isn't merged. `/night-flow:morning` says so too, and has a step for a night PR that conflicts: a rebase, or a fix agent, on the owner's OK (#120).

## 0.4.29

- Each ticket gets its own free port: every agent run, gate and setup in its worktree has it in `PORT` (or the variables in the new `portEnv` setting), and two tickets at once never share one. Prep checks that the repo's e2e config reads it, and with a fixed port says so and proposes `cap` 1 or a config change. The ticket skill starts servers on `$PORT` (#130).

## 0.4.28

- A new setting, `copyFiles`: git-ignored files the tests need (`.env`, a local config), copied from the checkout into each new worktree; a path git doesn't ignore isn't copied, with a warning. Prep proposes it. `setup` is also found from `uv.lock`, `poetry.lock`, `requirements*.txt` and `pyproject.toml`, and makes each worktree its own `.venv`. Agents, gates and the tests run with the worktree's venv and code, never with the owner's active venv, whose packages can import the main checkout (#116).

## 0.4.27

- One check before the night, before any agent runs: `night-flow start` refuses to start, one line each, when `claude` is signed out, `gh` is older than 2.94.0, a ruleset or branch protection blocks the night's merges or its start tag, or GitHub doesn't name the default branch. It warns and goes on when no workflow runs on pull requests into `night/**`, a queued ticket is assigned to someone else, or nothing keeps the machine awake. `night-flow check` gives the same lines without starting a night, and prep runs it. The night starts from the repo's default branch, not `main`. The default branch's tests run once first (at most 15 minutes): what already fails there reaches every agent as not theirs, and the reviews don't count it (#112).

## 0.4.26

- The script is a package: `bin/night-flow` is a short entry point, and the code is in `bin/nightflow/`, one file per part (settings, GitHub, workspace, queue, ticket record, shipping, agent runs, live view, kinds of stops, report, and the night split by phase), none over 600 lines. No behaviour change (#160).

## 0.4.25

- A person's change during a night stops only the ticket it touches: a commit on a ticket's branch that night-flow didn't push stops it unmerged, checked before each push and before the merge, and the report names the commit; an issue edited while its ticket ran stops it before the merge. A person's commit on the night branch is allowed, rebased onto, and noted in the report. A PR merged by hand counts as merged (#146). Only a new issue with the night's label stops the night; the report lists the others under "Opened during the night" (#114).

## 0.4.24

- Shipping is a decision table: each look at a PR goes through one pure step (poll, re-run, merge or done), and a thin driver performs it; a new head commit also resets the re-run and GitHub's last refusal. One fix budget per ticket: `maxFixTries` per problem, and a new `maxTicketFixes` (default 4) for all its CI, gate and rebase fixes together. Each rebase for a conflict is a rebase try and the next look waits a poll, so a conflict GitHub is slow to clear can't loop. A PR with no CI gets the same merge retries and stall window. The merge-method fallback has its own lock, so two tickets refused at once drop a method only once (#145). While a PR waits on CI its slot is free for the next ticket; its fix waits for a slot, keeping the solo rule (#115). By default only GitHub Actions checks (and any a ruleset or branch protection requires) gate a merge; other apps' checks show on the board and in the report, and `requiredChecks` set in a file still decides (#117).

## 0.4.23

- Every agent run goes through one module for its role (tests, build, fix, rebase, ticket review, night review), with that role's checks inside, and the same test-guard rule for all: a test-writer line changed or deleted stops the ticket naming the file, and a test moved unchanged to another file passes. An agent that finds a test contradicts the ticket answers `test-wrong`, names both and changes nothing; the ticket stops with its own report line. A review's test run that rewrites a snapshot or lockfile is undone, and only a review that commits stops. The test writer must leave a clean tree. The ticket review's findings stay for later CI, gate and rebase fixes. The two reviews have their own names in run files and `models` (`ticket-review`, `night-review`; `review` still sets both). The review-fix PR and the report say "fixed" only where the fix changed a file the agent or the finding names, else "not verified" (#144, #136, #134, #135).

## 0.4.22

- A night's labels don't outlive it: when it ends, the script removes its label, `lane:*` and the `night-flow:` settings from every ticket in its queue (merged, stopped and not run), deletes each such label night-flow made (a `lane:*` only if prep created it) from the repo once no open issue uses it, and the report lists both in one line. The repo's own labels and `night-flow-stopped` stay; after Ctrl+C nothing is removed, so `--resume` still finds them. Prep removes a past night's stop label when it labels a ticket again (#137).

## 0.4.21

- A stopped ticket no longer waits for the owner: when the night ends (Ctrl+C too), the script closes its PR, deletes its `ticket/*` branch and worktree, and unassigns it, so the next night redoes it from the start. The board and the report say so. A ticket stopped by you stays for `start --resume`. Prep reads a stopped ticket's reason and asks the owner the question it stopped on. This replaces `retry` and `ship` commands: the owner doesn't act on a ticket during or after a night (#113).

## 0.4.20

- A ticket's status has one owner: each status change is a transition on the ticket record (start, merged, stopped, stopped by you), the first final status wins, and the night comments, labels or closes an issue only when its transition happened. So a ticket Ctrl+C stopped stays "stopped by you" when its thread ends late, and a ticket is recorded before it is assigned, so a crash in between leaves nothing a resumed night can't clean up. Each `start` is a new night in its own folder (`-2`, `-3` for later starts that day); a cut-off night is continued only with `start --resume` (`--new` is gone). The exit code counts a night stop from an earlier start of the same night. `night-flow clean` leaves a finished night's folder with only its report and the morning's risk split, and the morning skill runs it last (#143, #113).

## 0.4.19

- Building a night reads nothing from GitHub: `start` reads the repo's name and merge methods in one `gh repo view` (and the ruleset), then builds it. The rate-limit hooks belong to a `GitHub` transport each night has, not to a global the night overwrote. The issue field lists and the agents' handoff file names are each defined once; a test fails if a skill names a handoff file the list doesn't have. A worktree is opened and closed one way: a leftover folder from an earlier run no longer stops a ticket's or the review's worktree, and only a folder inside a night's `wt/` is ever deleted. The night review reads only the first spec, on purpose, and says so (#142).

## 0.4.18

- Every stop and notable event carries its kind from where it happens, and the report's Gaps read the kind instead of guessing from the words: `results.json` keeps a stop's `kind` next to its `reason`, and the night's stops a `kinds` map; a `night.log` line is the time, an optional `[kind]` tag, then the text. A fix or rebase agent that changes the acceptance tests now shows as "tests changed" (it showed as CI, gate or rebase), and a PR closed without merging as "PR closed by a person". The old word tables stay only for older nights, per line and per reason, so a night with mixed versions renders right. The morning retro reads the kinds, with the same fallback. The Gaps text for a test-guard stop names both cases, a wrong guard and a weakened test, and blames neither (#141, #123).

## 0.4.17

- `PRINCIPLES.md` holds what every night-flow change keeps: deterministic, zero setup, prep says how to run, a designed UI, no pollution, quality without waste. AGENTS.md points reviews at it (#126).

## 0.4.16

- Both READMEs say the same about CI: optional; a PR with no CI runs the repo's tests on this machine, and with nothing to run it never merges. Prep checks that the owner's own shell finds the short command and, if `~/.local/bin` isn't on their PATH, gives the line to add and the start command with its full path (#125).

## 0.4.15

- Prep's last message says what keeps the machine awake (a Mac's lid must stay open; nothing keeps Linux awake) and gives a cost ceiling and a likely figure from past nights, with a note on subscription limits. Prep defines its in-house terms (`ready-for-agent`, `ready-for-human`, prefactor, a blocker's internal id) and no longer names another plugin's ticket template (#124).

## 0.4.14

- Morning checks each risk flag before listing it: it reads the data, test or caller that would make the flag real, and a flag it can show is harmless goes to routine with one line why (#123).

## 0.4.13

- Four quick fixes: closing an issue after a cut-off night posts its "Merged into" comment at most once; the new-issue check reads the same queue limit as the night's snapshot; `night-flow review` keeps the night's service folder out of git on a clone where `start` never ran; the status file is written whole (a temporary file, then renamed), so a write cut off half-way leaves the previous file readable (#140).

## 0.4.12

- The ticket review, the night review and the review fix follow a change to what a file, schema or function accepts to every reader or caller, found by a search: each review lists them as covered, not affected or a finding, and a fix for one reader covers the others (#121).

## 0.4.11

- A `night-flow:solo` ticket waits, up to `calmWaitMinutes` (15), for a calm machine: low load and, on a Mac, no thermal throttling or low power mode. It samples the machine while it runs; its PR and the report say whether its timing ran on a calm machine, with the numbers. `calmCheck: false` turns it off (#102).
- The board shows every state, warning and stop reason: a stop's full reason wrapped to three lines and what happens next, "won't run tonight: #12 stopped" for a ticket behind a stop, each fix try with its count and cause, review findings with the worst one, waits for a calm machine or a limit, and the night's warnings under the header. At the end of a night a terminal shows only the summary box, with each merged PR's URL and each stop's reason, and `Next: /night-flow:morning`; the report stays in `report.md` (#103).
- The review-fix PR's body has a Summary, a Findings table (fixed or left, the file, the test that shows it), Evidence, Left for the morning and Merge danger, written by the script from the fix agent's answer (#108).

## 0.4.10

- The test guard protects only the test writer's own lines: the script records the hunks its commit added and stops a ticket only when one of them is changed or removed. The implementer may change other lines, in the same test files too; the PR, the report and the ticket review list each existing test it changed (#101).
- Required checks come from classic branch protection too, and a merge GitHub refuses stops its ticket at once with GitHub's reason, not after 12 minutes (#106).
- Nothing merges untested: a PR with no CI runs the `gates`, or the repo's own test command (`npm test`, `cargo test`, `go test ./...`, `pytest`, `make test`), and merges only if it passes. With neither it never merges, and a repo with no workflow and no test command doesn't start a night. `night-flow config` and prep say what would run (#107).
- Each ticket's agents get their own `TMPDIR`, deleted when the ticket ends, and every process an agent run leaves behind is stopped; a resumed night clears what a cut-off one left. Agent output goes to files, so a leftover server can't hang the night (#109).

## 0.4.9

- On a terminal, `night-flow start` prints one line before the live board instead of the settings dump. Settings that aren't defaults show in the board's header; `night.log` and piped output keep every line (#94).
- A done ticket's line on the board shows its PR's full URL as text, so Terminal.app and other terminals without OSC 8 links open it with a click (#97).
- `night-flow start` continues the latest night that was cut off, after midnight too, and runs the tickets that were in flight again from the start. `--new` starts a new night; a night with a report is never continued (#98).

## 0.4.8

- No setup beyond the install: the script merges each night PR itself once every check on its head commit has passed, by that commit's SHA. No auto-merge, no ruleset, no repo settings. If rebase merging is off, it squashes or makes a merge commit and says which. A PR with no CI merges after the gates pass locally, and the report says so (#93).
- No files in your repo: per-repo settings live in `~/.night-flow/<owner>-<repo>/config.json`, written with `night-flow config set`. `requiredChecks` defaults to every check on the PR plus any a ruleset requires, `setup` comes from the lockfile, and `night-flow config` says where each setting came from (#92).
- Prep proposes no repo file and no PR for night-flow's setup (#91).
- Setup is one Claude run and one command: prep installs the short `night-flow` command itself, checks `gh`, CI and the login in one line each, and picks from all open issues when none is labelled `ready-for-agent` (#96).
- A shorter README.

## 0.4.7

- Prep never proposes steps night agents can't do, such as a push or reading a CI log (#89).
- Prep reads the repo's rules on local resources before it proposes a `cap` (#90).
- Prep never commits or pushes to the default branch, and the guard blocks such a push in a prep session (#91, part).
- Prep picks the test writer from the acceptance criteria. A test writer that finds only by-hand criteria answers `no-tests` and the implementer still runs (#95).

## 0.4.6

- A coloured, grouped live view in the terminal: a progress header, a block per ticket with a spinner and timers, ✓ and ✗ marks, clickable issue and PR links, and a summary at the end (#83).

## 0.4.5

- `night-flow start` runs even when `caffeinate` can't start (#82).
- Prep reads only files that exist, so a normal run shows no red error step (#81).

## 0.4.4

- The night removes its worktrees when it ends, except for stopped tickets (#76).
- Fixed a race where a solo ticket could be left unrun at the end of a night.

## 0.4.3

- The morning report ends with the night's gaps (#14).

## 0.4.2

- One config per machine, on top of the repo's (#13).

## 0.4.1

- Morning shows the risky lines first, and its retro proposes checks (#5, #6).

## 0.4.0

- GitHub errors never end a night silently: `gh` retries, a rate limit is waited out with a plain line, fewer GitHub calls, and an unexpected error still writes the log, report and stop labels (#58).
- A green, clean PR that auto-merge forgot gets merged; a PR stuck past the stall limit stops its ticket, not the night (#59).
- An agent run that hits `maxBudgetUsd` stops only its ticket (#52); a usage limit that resets before the `deadline` is waited out (#8).
- Prep: the night's `label` from `.night-flow.json`, counts from a command, `maxBudgetUsd` explained per run, a quiet setup check (#53).
- Prep marks tickets that must run alone (`night-flow:solo`), asks about tickets that change data outside the repo, and suggests the night's `cap` (#56).
- Prep proposes a model and test writer per ticket (`night-flow:model-sonnet`, `night-flow:tests-off`); the report shows each ticket's setup (#62).
- The ticket agent runs every check the repo and ticket ask for, and writes the PR body and evidence images; the script publishes them, images on `assetsBranch` (#57, #54).
- A review per ticket before its push, with one fix round (`ticketReview`, on by default) (#7).
- The night review installs dependencies, runs the tests and checks the spec's testing items (#60).
- A live view per ticket in the terminal, waits on GitHub included (#63).

## 0.3.0

- `deadline`: after this local time no new ticket starts; running ones finish (#15).
- `night-flow setup` installs a short `night-flow` command; on a Mac, `night-flow start` keeps the machine awake itself (#16).
- Friendlier terminal output: where the log is, a heartbeat per running agent, a clean Ctrl+C that stops every agent, one line outside a git repo (#17).
- Prep says how many tickets are ready and flags duplicates; you decide tonight's set size (#12).

## 0.2.0

- One fix agent acts on the night review's findings (#19).
- Agents start with the repo's settings only, not your own skills, hooks and MCP servers (#20).
- Prep owns what tickets share: prefactor tickets and a `## night-flow notes` comment (#21), and sets lanes by the files tickets touch (#25).
- Leaner acceptance tests: one per criterion, no mocks of the project's own modules (#22).
- A model per agent role: `models` (#23).
- Less waiting between CI, tickets and the review (#24).
- Skill lines that changed nothing are gone; the README has a table of checks per agent (#26).
- CI runs the tests, ruff and the guard hook tests (#27), now also on `bin/night-flow` (#34); the repo has a short `AGENTS.md` (#28).
- `maxFixTries` (default 2): more than one try for the rebase agent and the fix agent, failed gates get fix runs too, and a rebase agent that changes an acceptance test stops the ticket (#18).
- `testWriter: false` runs without the separate test writer (#45).

