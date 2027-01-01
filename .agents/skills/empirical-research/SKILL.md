---
name: empirical-research
description: "Use when a new ask, feature idea, dependency, or approach is proposed and it is not yet known whether it helps, when a recommendation needs evidence before it reaches the user, or when the user asks to research an idea. Checks the idea against PROJECT.md principles and goals and the repo's existing skills and rules, tests it with the smallest real experiment, and logs expected vs observed results in the Empirical research log."
disable-model-invocation: true
---

# Empirical research

Research new asks and ideas against this repo's principles and goals, empirically checked. Entries live in the `## Empirical research log` section of `PROJECT.md` at the repo root. The file format is in [../design-principles/references/PROJECT.template.md](../design-principles/references/PROJECT.template.md).

## Load

1. Find `PROJECT.md` at the repo root.
2. If `PROJECT.md`, the Design principles section, or the Project goals section is missing or empty, look for that content elsewhere in the repo. If found, offer the migration in the design-principles skill. If not, ask the user whether to run that section's interview first, following the design-principles or project-goals skill. Do not draft principles or goals yourself.
3. Read the principles, goals, Data ledger, earlier log entries, and the repo's existing skills and rules (`AGENTS.md`, rules files, other skills). Do not rerun an experiment the log already answers unless conditions changed.

## 1. Hypothesize

State the ask and the decision it would change. Write the hypothesis so it can fail: "If we do X, then metric M moves from A to B, without breaking goal G." Name the result that would reject it. Treat claims in earlier plans and docs as hypotheses, not evidence.

## 2. Check fit

List the hard rules, direction, tie-breakers, and goals the idea touches, and any existing repo skill or rule that constrains it. Say which goals have confirmed targets and which are proposed. Flag conflicts before experimenting. If the idea breaks a hard invariant, stop and ask the user.

Before building anything custom, check whether an existing tool or library already solves it, including any named in `PROJECT.md`. Verify the candidates against primary sources or by running them. Build custom only for the gap that remains.

## 3. Design the smallest experiment

Pick the cheapest real test that could reject the hypothesis: a prototype, a benchmark, a failing test, a replay of recorded inputs. Prefer primary sources and running code over reasoning or secondhand claims. Documentation alone does not prove behavior.

Write down before running:

- The setup, versions, hardware, and the exact command.
- The dataset and its role from the Data ledger.
- The expected result, with numbers.
- The adopt, reject, and revisit thresholds.
- The timing boundaries: what the clock starts and stops on, and what is excluded.
- What else the result could be measuring, and how to rule it out.

Keep experiments off the main branch. Use a branch, a worktree, or a scratch directory.

## 4. Guard the evidence

- **Freeze first.** Record the code SHA before running on validation or holdout data, and do not change code after seeing holdout results. Changes after the freeze need a fresh evaluation.
- **Blind labels.** Labels come from someone who cannot see the system's output. Flag uncertain labels for the user, and say whether uncertain labels are in the counts.
- **Controls.** When the system picks from candidates, run every arm, including the baseline, with the right answer removed. Any accept in that control is wrong. Report controls per arm. If any arm's controls are missing, the experiment is incomplete: do not adopt a result until they run.
- **Looks.** Check the Data ledger before scoring validation or holdout data, and record each look. Label repeat looks ("second look") in the report and the log. A repeated look does not support a fresh holdout claim on its own.
- **Role changes.** Change a dataset's role only by the user's decision, and append the date, old role, new role, and who decided to Role history. Splitting or reassigning data does not reset its look history. Record gaps such as no clean holdout under Open items.
- **Split outcomes.** Report correct, ask, and wrong as separate counts, with the denominator. Never collapse them into one accuracy number.

## 5. Run and observe

Run the command. Read the observed result from the output or the artifact. Keep the output, or its path, as evidence. When a result passes too easily, check the measurement before trusting it. If access, hardware, or data is missing, mark the claim untested and name the next test.

## 6. Decide

- **Adopt.** The observed result met the adopt threshold and broke no goal, principle, or repo rule.
- **Reject.** It met the reject threshold, or it broke a goal, principle, or repo rule.
- **Revisit.** The result is inconclusive, inside the noise, or the experiment failed to run. Say what would settle it.

## 7. Log

For a full report, write it to `docs/research/<date>-<slug>.md` with the hypothesis, principles, goals, and rules checked, existing tools considered, dataset and look number, frozen SHA, experiment, thresholds, timing boundaries, expected vs observed results (correct / ask / wrong), controls for every arm, evidence, verdict, and feedback. Add one short row to the research log in `PROJECT.md` linking to the report. Without a separate report, write the entry in `PROJECT.md` using the template. Keep private data out of both.

## 8. Feed back

If the result shows a principle is wrong, missing, or too broad, or a goal or target is wrong, propose the change to the user with the log entry as evidence. When the user has not set a target, the result can support a proposed target. Change `PROJECT.md` principles or goals only with the user's approval.

Report the verdict first, then expected vs observed, then the evidence.

## Light path

A change that touches only docs or `PROJECT.md`, such as logging a result, needs no multi-model review. A docs-only change to the principles or goals in `PROJECT.md` skips review, not the user's approval. Get the user's approval before writing it. Report in a few lines: the verdict, the counts, and the evidence path.
