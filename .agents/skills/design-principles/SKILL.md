---
name: design-principles
description: "Use when a design or implementation decision has two or more workable answers, when a decision keeps getting re-argued, when you are about to ask the user which way to go on a reversible choice, or when the user asks to write, review, migrate, or eval this repo's design principles. Reads and updates the Design principles section of PROJECT.md at the repo root."
disable-model-invocation: true
---

# Design principles

Durable, repo-specific hard rules, settled direction, and ranked tie-breakers. They live in the `## Design principles` section of `PROJECT.md` at the repo root. The file format is in [references/PROJECT.template.md](references/PROJECT.template.md).

## Load

1. Find `PROJECT.md` at the repo root (`git rev-parse --show-toplevel`).
2. If it exists and its Design principles section has content, read the Hard rules, Direction, Tie-breakers, and Decision log.
3. If not, look for this content elsewhere in the repo: repo-local skills with these names, `AGENTS.md`, `CLAUDE.md`, rules files, ADRs, decision docs. If you find some, offer to migrate it (see Migrate). If you find none, run the interview before drafting anything. Do not draft from code or history first.

## Interview

Ask the user. Use the tool's question UI if it has one (Claude Code's question tool, Cursor's question prompt), otherwise ask in chat. Ask a few questions at a time and wait for answers. Skip a question the user already answered.

1. What is this project for, and who uses it?
2. When two approaches both work, what do you usually pick, and why? Give a real example.
3. What have you already settled about the product, platforms, or architecture? What have you corrected an agent or reviewer on more than once here?
4. What must never happen, even if it costs speed or features?
5. Which matters more here: compatibility or simplicity, speed of change or reliability, fewer dependencies or fewer lines? Ask only the tradeoffs that fit the project.
6. Where would your usual answer not apply?

Then, and only then, read code, commit messages, PR review comments, and ADRs to sharpen the wording and find a dated source for each principle. Cite where each example came from. Show the draft and write it only after the user approves. If `PROJECT.md` does not exist, create it with the template's headings.

## Migrate

For a repo that already records principles, goals, or research notes outside `PROJECT.md`:

1. List every place the content lives, with paths.
2. Draft `PROJECT.md` from it. Put each decision in one place only: a hard rule, direction item, or tie-breaker under Design principles, a measurement under Project goals. Where two sources disagree, list the conflict and ask the user. Do not pick a side.
3. Show the draft, the conflicts, and what would be dropped as a duplicate. Write only after the user approves.
4. Propose, but do not make, the follow-up edits that remove the moved content from its old locations. Delete repo-local skills that duplicate these skills, without stubs, so the global skills apply. Leave a one-line pointer to `PROJECT.md` in `AGENTS.md`.

## Write a principle

Use three groups, in this order:

- **Hard rules.** Never broken.
- **Direction.** Settled decisions about the product, platforms, or architecture. Not ranked. One bullet each: ID, decision, date, and source. Add a short reason only if it helps.
- **Tie-breakers.** Ranked by priority. When two conflict, the higher one wins unless its counter-case applies.

Write each tie-breaker as:

```markdown
#### DP-1. <Statement: one sentence, specific to this repo, that picks a side>

- **Why.** The cost it avoids.
- **Settled.** A real decision it decided, with a date or a commit or PR.
- **Does not apply when.** The counter-case, if any.
```

A principle that restates a lint, type, or test adds nothing. Point to the check instead. Keep measurements in Project goals.

## Apply

1. Name the options.
2. Check the hard rules first, then Direction. Only options that fit both remain. Choose among them with the tie-breakers, highest priority first.
3. Decide, and name the principle and the decision it changed in your reply. A principle named without a decision behind it was not applied.
4. If no principle decides it and the choice is reversible, decide, proceed, and record the choice in the Decision log.
5. If no principle decides it and the choice is hard to reverse, or it sets product direction, ask the user.

## Grow

A decision that keeps getting re-argued is the signal to propose a principle. So is asking the user something a principle could have answered, or the user correcting the same kind of choice twice. File a settled product choice under Direction and a recurring tradeoff under Tie-breakers. Show the proposed text. Add it only after the user approves. If the lesson can be a lint, type, or test, propose that check instead of prose.

## Eval

Replay past decisions to test whether the principles predict what the user chose. Follow [references/replay-eval.md](references/replay-eval.md). Report each miss and propose a fix. Change principles only with the user's approval.

## Light path

A change that touches only docs or `PROJECT.md` needs no multi-model review. A docs-only change to the principles or goals in `PROJECT.md` skips review, not the user's approval. Get the user's approval before writing it. Report in a few lines: what changed, and whether the user approved it.
