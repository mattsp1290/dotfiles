# Replay eval for design principles

Tests whether the principles in `PROJECT.md` lead to the decisions the user actually made.

## 1. Collect decisions

Find 5 to 10 past decisions with a known outcome: merged PRs, review threads where the user chose between options, reverts, ADRs. Prefer decisions where two options both worked. Skip decisions made only because of a deadline or an outside constraint.

## 2. Freeze the rubric

Before replaying, write down:

- The principles version under test (the commit of `PROJECT.md`).
- What counts as a match: the principle-based choice equals the recorded outcome.
- The pass bar, for example at least 80% matches with no miss on a hard invariant.

## 3. Replay blind

For each decision, give a fresh agent only the situation as it stood before the choice, the options, and the principles. Do not include the outcome, the PR discussion, or later commits. Use a separate checkout or export of the earlier commit so history does not leak. Ask it to pick an option and name the principle it used.

When a fresh agent is not available, replay in this session: write the pick and the principle before looking up the outcome.

## 4. Score

| Decision | Options | Recorded outcome | Replay pick | Principle cited | Match |
| --- | --- | --- | --- | --- | --- |

Check the replay agent's transcript to confirm it did not read the outcome.

## 5. Report and propose

- Pass or fail against the frozen bar.
- For each miss: the principle was missing, too vague, missing a counter-case, or ranked wrong.
- Proposed edits. Apply them only after the user approves, then rerun the replay on the same decisions plus any new ones.
