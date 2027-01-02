---
name: implementation-plan
description: Create a repository-grounded implementation plan by comparing independent Opus, Sol, and agy proposals through the Claude, Codex, and agy subscription CLIs, then selecting and refining one design. Use for substantial changes needing planning before implementation, not immediate implementation or a short checklist.
---

# Implementation Plan

Follow [trusted agent execution](../_shared/trusted-agents.md) for all CLI and native agent launches, including before/after repository verification for phases expected to leave source unchanged.

Produce a plan another coding agent can execute. Keep the `$implementation-plan` entry point and numbered plan format for `$plan-pr-loop`. Planning does not authorize implementation, publication, or provisioning.

The workflow is **ground → propose three approaches → select a base → refine → verify**. The caller owns research, selection, and all final edits. By default, obtain Opus through `claude`, Sol through `codex`, and Gemini 4 Neon through the `agy` CLI, even when the caller is one of those agents. If a CLI explicitly reports exhausted subscription usage, replace that seat with a fresh native subagent of the calling agent, following the [usage-limit fallback](references/panel.md#usage-limit-fallback). Use existing subscription logins; never switch to API billing or silently substitute a model.

This adapts pstack's [arena](https://github.com/cursor/plugins/tree/main/pstack/skills/arena), [architect](https://github.com/cursor/plugins/tree/main/pstack/skills/architect), and engineering principles. It uses the shared trusted-agent helper and requires no plugin or harness-specific tools. Read [references/panel.md](references/panel.md) for CLI mechanics and prompt contracts.

## 1. Ground the decision

- Resolve the invocation's repository root and applicable `AGENTS.md`, contributor guidance, issue tracking, dirty files, and relevant code/test/build paths. Follow actual call paths and verify existing symbols. Label proposed symbols explicitly.
- Normalize the plan name to one lowercase kebab-case segment. Resolve `<repo>/.agents/plans/<name>/` and reject traversal or symlink escapes outside the repository. Preserve an existing plan unless this request clearly revises it. Keep unrelated edits intact.
- Capture requested outcomes, constraints, non-goals, revision, affected areas, and observable acceptance criteria. Distinguish facts, assumptions, and unresolved decisions. Research authoritative sources when external contracts or current behavior matter.
- Read [references/plan-format.md](references/plan-format.md). Reuse application-context answers already supplied for this target. Otherwise ask together for the booleans `has_active_users` and `backward_compatibility_required`, and the feature-flag policy (`appropriate`, `not-appropriate`, `decide-per-pr`; `not-applicable` only when both booleans are false). Continue independent research while awaiting answers. Never invent confirmation: unanswered required fields block **Ready**, not useful draft work.
- Write `research/brief.md`: the request, known context answers, the commit plus a hash/inventory of relevant dirty and untracked content, a concise repository map, repository-relative file pointers and line numbers, contracts, relevant tests, constraints, and evidence gaps. Include applicable instructions needed by the panel. Redact secrets and omit credential-bearing files. All seats receive the same brief and direct access to the actual checkout; they choose which additional files, tools, and probes to inspect. Refresh it if material facts change.
- Before seeing proposals, define 3–6 task-specific selection criteria and hard constraints in `research/decision.md`. Prefer clear ownership and types, fewer layers and moving parts, the smallest coherent change, and tests proving user behavior. Avoid speculative platforms and unnecessary compatibility layers.

## 2. Obtain three independent proposals

Read [references/panel.md](references/panel.md). Run the helper's `doctor` before launching models. Use the documented native-subagent fallback for confirmed usage exhaustion; resolve other CLI/auth/model failures without substituting another provider. The helper locates CLIs on PATH; it does not install them or change login/configuration state.

Create one proposal prompt from the shared brief and contract. Run fresh sessions concurrently when possible. Store each invocation under a new `research/proposals/<attempt>/` directory using the helper. Each seat proposes **one complete implementation approach**, with tradeoffs, evidence, data ownership/interfaces, ordered work, and verification. They do not see each other's output or the caller's preferred design. Ask each seat to return a proposal without implementing code or editing the plan. Keep seats independent and avoid recursive panel invocation. Use normal tools and checkout access, then verify repository state before the caller makes edits.

Read every successful proposal end to end. Three model labels do not prove three designs. Compare ownership, boundaries, data flow, migration, and execution strategy. If approaches are materially identical, record convergence and request a different viable approach from converging seats, naming a concrete unresolved design axis without sharing other proposals. Do not manufacture a bad alternative. After one bounded divergence pass, record unavoidable convergence: require three usable seat proposals, including any documented usage-limit replacements, but never claim three distinct designs if the problem admits fewer.

For confirmed usage exhaustion, use the native-subagent fallback immediately instead of retrying the exhausted CLI. For other missing, empty, wrong-model, or unusable responses, retry only that seat once after correcting a concrete problem. Preserve partial artifacts and give the exact recovery action if it still fails. A draft with missing seats remains `Status: Blocked`; self-review or a silent dropout cannot make it Ready.

## 3. Select and improve one design

Before scoring, verify the packet still reflects current source facts and user answers. If late or corrected context changes a hard constraint, selection criterion, compatibility requirement, or rollout policy, refresh the brief and regenerate **all three** proposals in new output directories. Mark the earlier proposals superseded. If a base was already selected, reopen selection; never refine a design chosen against stale constraints.

Score each viable approach against the predeclared criteria with evidence, not model reputation, verbosity, or majority vote. Check hard constraints first. Choose the base a maintainer can extend with the least hidden state and fewest special cases. Use simplicity to break a genuine tie.

Record the base, rejected alternatives and reasons, useful ideas adopted, convergence, and unresolved tradeoffs in `research/decision.md`. Graft only ideas fitting the chosen ownership and interfaces; do not average incompatible architectures. Ask the user only when selection requires a product choice, changes an explicit constraint, or commits to a material tradeoff evidence cannot settle. Otherwise choose and proceed.

Where a cheap experiment can settle a disputed fact, run an isolated disposable probe and record its result. Do not add production implementation during planning. If a necessary experiment is unauthorized or unavailable, retain the assumption and a concrete validation gate.

Write the numbered plan using [references/plan-format.md](references/plan-format.md): overview, cohesive implementation work files, and execution handoff. Specify types and boundaries before downstream logic. Group independently verifiable units into a short, ordered PR sequence in the handoff. Include compatibility, migration, error/recovery, telemetry, rollout, and rollback as relevant to the target and confirmed context. Name exact commands and observable acceptance conditions. For cross-repository dependencies, read [references/cross-repository-requests.md](references/cross-repository-requests.md).

## 4. Refine constructively

Read [references/review-protocol.md](references/review-protocol.md). Give **all three seats fresh sessions** with the same selected-plan snapshot, request, and source evidence. Use each provider’s CLI unless its usage is exhausted, in which case use a fresh native subagent under the same fallback rule. Ask how to make the selected design executable and verifiable, preserving coherent architecture. Use constructive refinement rather than an adversarial persona or another competition.

Record findings and dispositions under `research/refinement/`. Verify claims in the repository before accepting them. Fold corrections into affected documents; explain material rejections in the disposition record. Recheck changed boundaries and acceptance criteria. If a correction materially changes the design or leaves a blocking finding unresolved, send the revised snapshot to all three for one focused follow-up. After that pass, unresolved material issues leave the plan Blocked with owners and unblock actions; do not loop indefinitely or declare perfection.

## 5. Verify and deliver

- Every explicit outcome maps to a work package, planned PR and observable acceptance criterion. Check that each PR can land with passing builds and tests on its intended base.
- Existing paths, symbols, claims, links, and dependencies resolve. Proposed paths name an existing parent or insertion point.
- Overview, decisions, work order, contracts, and handoff agree after refinement. The overview links the decision record and identifies the final plan snapshot reviewed.
- All three seats completed proposals and refinements through their CLIs or documented native-subagent replacements; material findings have evidence-backed dispositions. Distinguish proposed verification from experiments actually run.
- A Ready overview has valid user-confirmed `application_context`, no blockers, and concrete integration gates. Otherwise use `Status: Blocked` with exact recovery actions. Preserve the application-context digest contract for `$plan-pr-loop`.

For both Ready and Blocked plans, show the full absolute path to the plan directory on its own line in inline code immediately after the overview link.

Use [references/summary-style.md](references/summary-style.md) to report the chosen design, why it won, useful adopted ideas, review coverage, blockers, and first implementation action. Do not claim implementation occurred.
