# A review gate, not a freeze, for the test writer's tests

A later agent (the code agent, a review fix, a CI fix) may change a test the test writer wrote, or a test that existed before the night, if it gives a reason; the ticket review must accept that change before the merge. The night fix changes no such test: a finding that needs one changed is left for the owner. The script supplies the fact list: the test writer's files and the commits that changed them since, from git. The review finds the changes to older tests and to check configs in the diff itself: listing them by file name was a pattern rule that missed each tool it didn't know (#588). Line-level protection, with its timeout regex and per-language test parsing, caused false stops on every new framework (#101, #437, #452, #506, #514).

## Considered options

- A hard freeze (any change to those files stops the ticket): simple and strict, but brings back false stops when a test file is shared or a timeout must rise.

## Consequences

- The risk moves to the review: it may approve a weakened test. Its skill names the patterns to refuse (a removed assertion, a skipped test, a loosened check config).
