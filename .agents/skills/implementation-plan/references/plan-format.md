# Plan Format and Quality Bar

Write for a coding agent that did not participate in planning. The agent must be able to implement the change without reconstructing the architecture or guessing what “done” means.

## Required document set

Use numeric prefixes so a filesystem listing preserves reading order. Scale the middle files to the change, but always create a series rather than one monolithic document.

```text
<plan-name>/
├── 00-overview.md
├── 01-<first-domain-or-readiness-gate>.md
├── 02-<next-work-area>.md
├── ...
└── NN-execution-handoff.md
```

`00-overview.md` must contain:

- planning status and a clear statement that implementation has not occurred;
- a user-confirmed application-context record in the exact structure below;
- the repository-inferred change type and affected areas;
- the requested outcome and measurable success criteria;
- scope, non-goals, and constraints;
- repository-grounded findings that drive the design;
- selected design and reasons, with a link to `research/decision.md` comparing all three seat proposals and identifying any native-subagent usage-limit replacements;
- proposal/refinement coverage and the SHA-256 of the final reviewed packet; distinguish later local corrections from that snapshot;
- the clearest relevant change model, such as target architecture, before/after control or data flow, configuration transition, or dependency transition;
- risks, assumptions, unresolved decisions, and stop/go gates;
- a document map with one-line purposes and a link to the handoff’s PR sequence;
- when external requests exist, their canonical locations, owners, demonstrated/prospective consumers, affected work packages, blocking status, and exact unblock evidence, including any proposed new repository.

Keep deliberation artifacts under `research/`: the shared brief, selection rubric and decision record, per-provider proposals, refinement packets/results, and finding dispositions. They are evidence, not numbered implementation work packages. Link the decision record from the overview; keep the numbered plan readable without replaying transcripts.

## Application-context record

Put exactly one fenced `json` block under an `## Application context` heading in `00-overview.md`:

```json
{
  "application_context": {
    "has_active_users": true,
    "backward_compatibility_required": true,
    "feature_flags": "appropriate",
    "confirmation_digest": "<lowercase-sha256>",
    "confirmed_at": "<RFC3339 timestamp>"
  }
}
```

Use booleans for the first two fields. `feature_flags` must be one of `appropriate`, `not-appropriate`, `decide-per-pr`, or `not-applicable`; use `not-applicable` only when both booleans are false. Compute `confirmation_digest` as the lowercase SHA-256 of this UTF-8 byte sequence, using lowercase `true` or `false` and literal NUL separators:

```text
implementation-plan-application-context-v1\0<has_active_users>\0<backward_compatibility_required>\0<feature_flags>\0<confirmed_at>
```

The timestamp records when the user supplied or corrected the answers. Text immediately outside the JSON block may explain implications, but it must not contradict the structured values. If either required boolean is unanswered, omit the JSON block, set `Status: Blocked`, and name the missing answer and owner. A plan without a valid block is not ready for `$plan-pr-loop`.

When `feature_flags` is `decide-per-pr`, mark every behavior-changing work package with a feature-flag decision gate. Otherwise apply the recorded strategy directly to relevant work packages. Describe concrete compatibility surfaces—APIs, stored data, configuration, and workflows—in the affected work files rather than relying only on the overview boolean.

Classify each unresolved decision as blocking or non-blocking. A plan with an unresolved blocking decision must show `Status: Blocked`, the decision owner, and the exact action that unblocks implementation. Do not describe that plan as implementation-ready.

Create middle files around cohesive implementation work. Prefer architectural boundaries, dependency boundaries, or verification gates over arbitrary file-count targets.

`NN-execution-handoff.md` must contain:

- dependency-ordered work packages;
- a short ordered list headed **Planned PRs (execution guidance, not requirements)**, followed by the implementation instructions below;
- the files, symbols, interfaces, or schemas each package changes;
- prerequisites and parallelization constraints;
- verification commands or procedures for each package;
- integration and regression gates;
- a final definition of done;
- deferred work and follow-up items.

### Planned PRs

Record the target repository’s integration branch beside the list. Substitute
its actual name for `main` throughout the handoff if it differs.
Use one row per coherent change in landing order, even for a single PR.
Give each row a label (P1, P2, …), outcome, work-package links, dependencies,
rough size and build/test commands. Keep requirements in the work packages.
A package can span PRs and several related packages can land together.

About 500 changed lines of the project's own code, including tests, is a rough
guide. Never split just to hit a number. Each PR must build and pass tests on
its base without later work. Keep a naturally coherent change together.
Put vendored or third-party code in its own PR or a Git submodule. Record the
upstream version or commit and keep local integration changes separate.

### Implementation instructions to include in the handoff

Once authorized, build, test and open one planned PR at a time. Inspect its
actual diff and split oversized work at a coherent, independently passing
boundary before review. Review and merge within existing permissions, then
branch the next PR from updated `main`.

Only while waiting on Matt or slow CI may you make a short stack, and only
if the calling workflow permits it. Keep `$plan-pr-loop` sequential.
Branch a child from its parent and target the parent branch so the PR shows
only the child's changes. Merge parent fixes into children in order. Never
rebase shared branches or force-push. Land bottom-up, only into `main`.
After the parent lands, including by squash, fetch and normally merge updated
`main` into the child, resolve conflicts, retarget the PR to `main` and push
normally. Verify the child-only diff and rerun checks on the new base.

## Work-package content

For each meaningful work package, specify:

1. Goal and prerequisite state.
2. Repository evidence and relevant existing patterns.
3. Exact change surface: paths, symbols, interfaces, configuration, and migrations. Label files and symbols that do not exist yet as `new` or `proposed`.
4. Intended behavior, invariants, error paths, compatibility requirements, and lifecycle concerns.
5. Tests and observable acceptance criteria.
6. Dependencies, risks, edge cases, and explicit exclusions.

Use small pseudocode, tables, trees, or state diagrams when they remove ambiguity. Do not write large implementation-ready code blocks that will become stale before coding starts.

## Grounding rules

- Inspect before asserting. Existing repository references must resolve. Label proposed paths and symbols as `new` or `proposed`, and anchor each one to an existing parent path or insertion point.
- Mark conceptual API names as conceptual. Do not present invented names as an existing contract.
- Separate verified facts from proposals and assumptions.
- Record important dirty-worktree constraints when they affect implementation. Do not treat unrelated user changes as plan work.
- Preserve user decisions. Do not expand the product or authorize external changes through the plan.
- Name the owner and resolution point for any decision that the implementer cannot make safely.
- Put risky or irreversible actions behind explicit readiness and rollback gates.
- Never include credential values, tokens, passwords, private keys, session identifiers, or unredacted connection strings. Refer to secret variable names and redacted examples only.

## Writing rules

- Use one stable term for each component or concept.
- Prefer active voice and direct verbs.
- Put one instruction or acceptance condition in each sentence or list item.
- Keep uncertainty when the evidence is uncertain. Never convert “may” into a fact.
- Avoid vague verbs such as “handle,” “support,” “update,” or “ensure” unless the following text defines the observable result.
- Avoid prose that only says to follow best practices, add tests, or update documentation. Name the behavior, test level, and acceptance condition.
- Keep each file internally useful but avoid copying whole sections across files. Use links for shared decisions.
