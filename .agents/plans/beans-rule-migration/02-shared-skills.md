# Shared skill migration

## Goal and prerequisite

Replace all default Beads behavior in the six named source skills with the current Beans contract. Begin after the active `beans.md` rule is drafted so terms and recovery semantics agree.

## Work package 3: graph-generating skills

Change surface:

- `existing .agents/skills/big-change/SKILL.md`
- `existing .agents/skills/new-project/SKILL.md`

Replace all user-facing Beads/`bd` terms and examples with Beans/`bn`. Remove the `.beads` existence check and `bd init`; `bn` lazily creates a project directory in its hub on the first write. Keep the single epic, `--parent`, task dependency, short-title, details, label, priority, and `--silent` conventions, using `bn create`, `bn update`, `bn dep add`, `bn children`, `bn ready`, `bn dep tree`, and `bn dep cycles`.

Before retaining the existing epic-status strategy, verify the available `bn` workflow statuses and JSON fields with `bn prime` or `bn --help`. If `in_progress` is not a valid status, replace the strategy with a documented method that keeps rollup epics out of `bn ready`; do not carry an unverified Beads status claim forward.

Acceptance:

- Each generated script contains only `bn` tracker commands and no `.beads` or `bd init` branch.
- The instructions still create exactly one parent epic, attach work with `--parent`, create ordering edges only between task issues, and test for dependency cycles.
- The final validation commands are valid current `bn` commands.

## Work package 4: autonomous-execution and handoff skills

Change surface:

- `existing .agents/skills/bead-swarm/SKILL.md`
- `existing .agents/skills/handoff/SKILL.md`

Rename tracker-facing language and commands from Beads/`bd` to Beans/`bn`, including the skill description where it tells agents which tracker it runs. In `bead-swarm`, retain serialization around mutations but replace embedded-Dolt lock/error guidance, `.beads` authoritative-state warnings, `bd dolt pull`, and tracked Beads-state commits with Beans hub semantics: mutations self-commit/push, `bn status` observes hub state, `bn sync` forces synchronization, `bn doctor` diagnoses failure, and exit code 4 signals a hub lock. Remove branches that attempt to commit tracker-state paths into the target project, because Beans state lives in the hub.

In `handoff`, detect Beans through `command -v bn` plus a non-mutating `bn status` probe rather than `.beads` plus `bd`. Replace issue creation, update, close, ready, and synchronization instructions with their `bn` equivalents. Remove `bd dolt status` and `bd dolt push`; code Git push remains separate from the automatic Beans hub push.

Map recovery operations explicitly in `bead-swarm`: replace `--append-notes` with `bn note <id> <text>` or documented `bn update --note <text>`; replace release-to-`open` flows with `bn update <id> --status active --assignee "" --note <text>` after checking the repository workflow permits `active`; use `bn reopen <id>` only when re-opening a closed issue; and use a configured, validated blocked status with `--note` for a genuine blocker. Do not retain `--append-notes`, Beads `open`, or any unverified status. Exercise every claim, release, blocked, partial-work, no-push, close, and verification snippet against current `bn --help` and a disposable Beans fixture before accepting this package.

Acceptance:

- No `bd`, `.beads`, `dolt`, `--append-notes`, or tracker-state-path commit instructions remain in either skill.
- The workflow never asks an agent to manually push or commit the Beans hub after a mutation.
- The serialized-flow and failure/recovery guidance points to `bn status`, `bn sync`, `bn doctor`, and a bounded response to hub-lock exit code 4.

## Work package 5: Ralph and learning-loop task references

Change surface:

- `existing .agents/skills/ralph/SKILL.md`
- `existing .agents/skills/learning-loop/SKILL.md`

Replace `bd show` task-title lookups and `--beads` terminology with `bn show` and `--beans` terminology. Replace `bv --robot-triage`, used by the normal Autopilot path, with `bn ready --json` and documented priority selection before `bn update <id> --claim`.

For Ralph's epic-only selector, do not preserve the Beads-specific `bd list --all --limit 0 --json` plus `issue_type`/`parent` JSON parser. First validate the supplied identifier as an epic with the exact `bn show --json` field proven by the current CLI. Then traverse descendants breadth-first or depth-first: call `bn children <id> --json` for the epic and every discovered child, retain a seen-ID set to prevent repeated traversal, and collect every descendant, including nested sub-epics. Intersect that ID set with `bn ready --json`, select deterministically by documented priority and tie-breaker, and recompute the traversal after each close. If the eligible set is empty, report no ready descendant; never select a global ready issue. Add a preflight gate that requires successful `bn` commands and a valid epic identifier before any claim or mutation. Use `bn update <id> --claim` to claim and `bn close <id> -r` to close, rather than declaring a Beads-only status transition.

Acceptance:

- Ralph never uses a global ready item in epic mode when the requested epic has no ready descendants.
- Both skills use valid Beans title lookup, ready-item selection, and task mutation commands.
- A disposable nested-epic fixture proves selection of a ready grandchild, exclusion of a blocked descendant, and the no-ready-descendant stop path.
- `rg -ni '\\bbd\\b|\\bbv\\b|\\.beads|dolt|beads'` across all six listed `.agents/skills/*/SKILL.md` files returns no matches.

## Dependencies and exclusions

Packages 3 through 5 can be edited in parallel after package 1, but integration validation must run over all six together. Do not convert unrelated `.agents` skills in this request. Treat any required behavior unsupported by `bn prime` as a stop-and-clarify point rather than inventing a Beans flag or JSON schema.
