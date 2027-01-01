---
name: project-goals
description: "Use when planning or finishing work and success needs a definition, when reporting progress or claiming a goal is met, when a target looks wrong or is still proposed, or when the user asks to write, review, migrate, or measure this repo's goals. Reads and updates the Project goals section of PROJECT.md at the repo root, for the whole project and each subsystem."
disable-model-invocation: true
---

# Project goals

How success is measured for the whole project and for each subsystem. Goals live in the `## Project goals` section of `PROJECT.md` at the repo root. The file format is in [../design-principles/references/PROJECT.template.md](../design-principles/references/PROJECT.template.md).

## Load

1. Find `PROJECT.md` at the repo root (`git rev-parse --show-toplevel`).
2. If it exists and its Project goals section has content, read the project-wide goals, the subsystem goals, and the measurement rules.
3. If not, look for goals elsewhere in the repo: repo-local skills with these names, `AGENTS.md`, plans, research docs. If you find some, offer the migration in the design-principles skill. If you find none, run the interview before drafting anything. Do not draft goals from code or history first.

## Interview

Ask the user. Use the tool's question UI if it has one (Claude Code's question tool, Cursor's question prompt), otherwise ask in chat. Ask a few questions at a time and wait for answers.

1. What does success look like for this project in six months? What would make you call it a failure?
2. What are the subsystems? For each, what does "good" mean?
3. Which numbers do you already watch, and where do they come from?
4. What must not get worse while other goals improve?
5. Which goals matter most when they conflict?
6. What matters that you cannot measure today?

Then measure the current value of each goal by running its check, and read code and CI to find existing commands. Mark any value you could not measure as `unmeasured`. Show the draft and write it only after the user approves. If `PROJECT.md` does not exist, create it with the template's headings.

## Write a goal

Record goals in a table, one row per goal, under Project-wide or under a subsystem heading. Each goal records:

- **Metric.** What is counted, with units, and how outcomes are split. For decisions that can be declined, count correct, ask, and wrong separately.
- **Measured by.** A command or check that prints the value. Prefer one that runs in CI. Name the dataset from the Data ledger.
- **Baseline.** The value when the goal was set, with the date.
- **Current.** The latest measured value, with the date.
- **Target.** The value that counts as success.
- **Target state.** `CONFIRMED` when the user set or approved the target, with the date. `PROPOSED` when an agent suggested it and the user has not confirmed it.
- **Status.** `met`, `not met`, `unmeasured`, or `unmeasurable`.

Mark a goal `unmeasurable` when no check can produce its value, and say why. Give it an acceptance check in words, such as a review by the user. Do not invent a proxy number and call it the goal.

## Confirmed and proposed targets

- Only a `CONFIRMED` target is binding. Never treat a `PROPOSED` target as a pass or fail bar, and never report work as meeting or missing one. Report the measured value next to it and say the target is proposed.
- When the user has not set a number, run the measurement, argue for a target from the result, and record it as `PROPOSED`. Ask the user to confirm it.
- Only the user moves a target to `CONFIRMED`. Record the change in Target history.
- Never move a confirmed target to fit a result. If it looks wrong, say so and ask the user.

## Enforce

For each measurable goal with a confirmed target, propose the mechanical check that guards it: a test, a CI step, or a benchmark gate that fails when the goal regresses. Write the check when the user agrees. Keep the prose entry as the record of the target, and let the check do the enforcing.

## Report

1. Run each goal's check. Read the value from its output, not from memory or an earlier run.
2. Compare against the confirmed target fixed before the work.
3. Update Current and Status with the date, following the Approval policy in `PROJECT.md`.
4. Report the numbers, the command and dataset that produced them, whether each target is confirmed or proposed, and any goal you did not measure.

For a performance number, keep the run count and spread with it, name what limits it, and state the timing boundaries: what the clock starts and stops on, and what is excluded.

## Light path

A change that touches only docs or `PROJECT.md` needs no multi-model review. A docs-only change to the principles or goals in `PROJECT.md` skips review, not the user's approval. Get the user's approval before writing it. Report in a few lines: what changed, and whether the user approved it.
