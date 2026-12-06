Three implementations of the same spec are in ~/bench/X.diff, ~/bench/Y.diff and ~/bench/Z.diff. The spec is bench/spec.md and its tickets are in bench/tickets.json.

The repo owner's decisions are in {answers}: their answers to open questions on the tickets, and the shared notes on the spec. They are the owner's decisions for all three implementations, whether or not a run saw them. A choice that matches one of them is in scope: never count it as scope creep or as a spec miss. A choice that goes against one is a spec finding.

Review all three on the same rubric: correctness against the spec, the tickets and the owner's decisions; test quality (behaviour from the outside, no weakened tests); code clarity; and scope creep. List the findings for each, then score each 1-10 per criterion with one line of reasoning. Don't guess which tool made which.
