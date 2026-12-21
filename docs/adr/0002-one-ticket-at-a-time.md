# One ticket at a time

A night builds its tickets one after another, in queue order, each starting from the latest night branch. Lanes, `--cap`, solo tickets, parking a ticket while its CI runs, and second tries are removed. Every real night so far ran one ticket at a time anyway (one lane, or every ticket solo), and the scheduler was a steady source of incident rules. A night has about 8 hours, so the time lost on nights of many small tickets is acceptable.

## Considered options

- Keep lanes and the cap: faster on nights of many small, independent tickets, but about 500 lines of scheduling, plus rebase-on-conflict between tickets of the same night.
